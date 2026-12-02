"""Desktop app pairing and the narrow token-scoped API its palette uses.

Pairing (docs/ARCHITECTURE.md): a signed-in web user creates a one-use code valid for ten
minutes; the desktop app exchanges it, with a device name, for an api_token (client_kind
'desktop', scopes read + capture + compile, 90-day expiry). The secret is returned once and
the desktop keeps it in the OS credential store; revocation uses the normal token controls.
"""

import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .ai_search import hybrid_search
from .api_tokens import TOKEN_FIELDS, TOKEN_PREFIX, TokenContext, token_session, visible_memory_clause
from .auth import token_hash, write_session
from .database import connection
from .memories import FIELDS
from .retrieval import trust_labels
from .search import search_memories

router = APIRouter(prefix="/v1", tags=["desktop"])
PAIRING_MINUTES = 10
DESKTOP_DAYS = 90
DESKTOP_SCOPES = ["capture", "compile", "read"]
MEMORY_COLUMNS = ", ".join("m." + name.strip() for name in FIELDS.split(","))


class PairRequest(BaseModel):
    code: str = Field(min_length=12, max_length=128)
    device_name: str = Field(min_length=1, max_length=120)


class QuickCapture(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    title: str | None = Field(default=None, min_length=1, max_length=240)
    note: str = Field(default="", max_length=20000)
    project_id: uuid.UUID | None = None
    source_app: str | None = Field(default=None, max_length=120)
    window_title: str | None = Field(default=None, max_length=300)
    url: str | None = Field(default=None, max_length=2048)


@router.post("/desktop/pairings", status_code=201)
def create_desktop_pairing(session: dict = Depends(write_session)) -> dict:
    code = secrets.token_urlsafe(18)
    with connection() as db:
        db.execute("DELETE FROM desktop_pairings WHERE account_id = %s AND used_at IS NULL", (session["account_id"],))
        db.execute("INSERT INTO desktop_pairings (id, account_id, code_hash, expires_at) VALUES (%s, %s, %s, now() + %s)",
                   (uuid.uuid4(), session["account_id"], token_hash(code), timedelta(minutes=PAIRING_MINUTES)))
    return {"data": {"code": code, "expires_in_seconds": PAIRING_MINUTES * 60}, "error": None}


@router.post("/desktop/pair", status_code=201)
def pair_desktop(payload: PairRequest) -> dict:
    device = payload.device_name.strip()
    if not device:
        raise HTTPException(422, detail="Name this device")
    secret = TOKEN_PREFIX + secrets.token_urlsafe(32)
    with connection() as db:
        pairing = db.execute("""SELECT id, account_id FROM desktop_pairings WHERE code_hash = %s AND used_at IS NULL
            AND expires_at > now() FOR UPDATE""", (token_hash(payload.code.strip()),)).fetchone()
        if pairing is None:
            raise HTTPException(401, detail="Pairing code is invalid, expired, or already used")
        token = db.execute(f"""INSERT INTO api_tokens (id, account_id, name, client_kind, token_hash, scopes, expires_at)
            VALUES (%s, %s, %s, 'desktop', %s, %s, %s) RETURNING {TOKEN_FIELDS}""",
            (uuid.uuid4(), pairing["account_id"], device, token_hash(secret), DESKTOP_SCOPES,
             datetime.now(timezone.utc) + timedelta(days=DESKTOP_DAYS))).fetchone()
        db.execute("UPDATE desktop_pairings SET used_at = now(), token_id = %s WHERE id = %s", (token["id"], pairing["id"]))
        email = db.execute("SELECT email FROM accounts WHERE id = %s", (pairing["account_id"],)).fetchone()["email"]
    return {"data": token | {"token": secret, "email": email}, "error": None}


# Palette endpoints (scoped token) ------------------------------------------------------------

def _visible_ids(db, context: TokenContext, ids) -> set[str]:
    ids = [str(value) for value in ids]
    if not ids:
        return set()
    clause, params = visible_memory_clause(context)
    rows = db.execute(f"SELECT m.id FROM memories m WHERE m.account_id = %s AND m.id = ANY(%s::uuid[]){clause}",
                      (context.account_id, ids, *params)).fetchall()
    return {str(row["id"]) for row in rows}


@router.get("/token/search")
def token_search(q: str = Query(default="", max_length=200), limit: int = Query(default=12, ge=1, le=50),
                 context: TokenContext = Depends(token_session("read"))) -> dict:
    """Keyword or hybrid search (as in the web app), limited to what this token may see, with trust labels."""
    session = {"account_id": context.account_id}
    common = dict(q=q, session=session, kind="all", domain=None, date_from=None, date_to=None, project_id=None,
                  tag_id=None, collection_id=None, memory_type="all", currency="all", limit=limit * 3, offset=0)
    result = hybrid_search(**common)["data"]
    with connection() as db:
        visible = _visible_ids(db, context, [row["id"] for row in result["items"]])
        items = [row for row in result["items"] if str(row["id"]) in visible][:limit]
        labels = trust_labels(db, context.account_id, [row["id"] for row in items])
    for row in items:
        row["status_labels"] = labels.get(str(row["id"]), {}).get("labels", [])
        row.pop("hybrid_score", None)
    context.record(row["id"] for row in items)
    return {"data": {"items": items, "match_mode": result.get("match_mode"), "ai_status": result.get("ai_status")}, "error": None}


@router.get("/token/memories/{memory_id}/preview")
def token_preview(memory_id: uuid.UUID, context: TokenContext = Depends(token_session("read"))) -> dict:
    """Memory fields, a bounded text preview, and visible related memories (titles only)."""
    clause, params = visible_memory_clause(context)
    with connection() as db:
        row = db.execute(f"SELECT {MEMORY_COLUMNS} FROM memories m WHERE m.id = %s AND m.account_id = %s{clause}",
                         (memory_id, context.account_id, *params)).fetchone()
        if row is None:
            raise HTTPException(404, detail="Memory not found")
        content = db.execute("""SELECT body FROM memory_contents WHERE memory_id = %s AND account_id = %s AND is_active
            AND provenance IN ('source', 'user', 'extracted') ORDER BY version DESC LIMIT 1""",
            (memory_id, context.account_id)).fetchone()
        related = db.execute("""SELECT r.relation_type, r.from_memory_id, r.to_memory_id, a.title AS from_title, b.title AS to_title
            FROM memory_relationships r JOIN memories a ON a.id = r.from_memory_id JOIN memories b ON b.id = r.to_memory_id
            WHERE r.account_id = %s AND (r.from_memory_id = %s OR r.to_memory_id = %s) ORDER BY r.created_at DESC LIMIT 20""",
            (context.account_id, memory_id, memory_id)).fetchall()
        visible = _visible_ids(db, context, [value for link in related for value in (link["from_memory_id"], link["to_memory_id"])])
        labels = trust_labels(db, context.account_id, [memory_id])
    body = content["body"] if content else row["user_note"]
    row["preview"] = body[:4000]
    row["preview_truncated"] = len(body) > 4000
    row["status_labels"] = labels.get(str(memory_id), {}).get("labels", [])
    row["related"] = []
    for link in related:
        outgoing = link["from_memory_id"] == memory_id
        other = link["to_memory_id"] if outgoing else link["from_memory_id"]
        if str(other) in visible:
            row["related"].append({"id": other, "title": link["to_title"] if outgoing else link["from_title"],
                                   "relation_type": link["relation_type"], "direction": "outgoing" if outgoing else "incoming"})
    context.record([memory_id, *[item["id"] for item in row["related"]]])
    return {"data": row, "error": None}


@router.post("/token/captures/text", status_code=201)
def token_capture_text(payload: QuickCapture, context: TokenContext = Depends(token_session("capture"))) -> dict:
    """Save a note or selected text that the user explicitly sent from the desktop app."""
    text = payload.text.strip()
    if not text:
        raise HTTPException(422, detail="Nothing to save")
    if context.project_ids is not None and (payload.project_id is None or payload.project_id not in context.project_ids):
        raise HTTPException(403, detail="This token can only save into its projects")
    if payload.url and not payload.url.lower().startswith(("http://", "https://")):
        raise HTTPException(422, detail="Source URL must be HTTP or HTTPS")
    title = (payload.title or text.splitlines()[0]).strip()[:240] or "Desktop capture"
    provenance = {key: value for key, value in {"source": "desktop", "app": payload.source_app, "window_title": payload.window_title,
                                                 "url": payload.url}.items() if value}
    memory_id = uuid.uuid4()
    with connection() as db:
        device = db.execute("SELECT name FROM api_tokens WHERE id = %s", (context.token_id,)).fetchone()["name"]
        provenance["device"] = device
        if payload.project_id and not db.execute("SELECT 1 FROM projects WHERE id = %s AND account_id = %s",
                                                 (payload.project_id, context.account_id)).fetchone():
            raise HTTPException(404, detail="Project not found")
        db.execute("""INSERT INTO memories (id, account_id, kind, title, captured_at, status, user_note, capture_method, capture_context)
            VALUES (%s, %s, 'snippet', %s, now(), 'ready', %s, 'desktop', %s)""",
            (memory_id, context.account_id, title, payload.note, json.dumps(provenance)))
        db.execute("""INSERT INTO memory_contents (id, account_id, memory_id, version, provenance, body, content_sha256, status, is_active)
            VALUES (%s, %s, %s, 1, 'user', %s, %s, 'ready', true)""",
            (uuid.uuid4(), context.account_id, memory_id, text, hashlib.sha256(text.encode("utf-8")).hexdigest()))
        if payload.project_id:
            db.execute("INSERT INTO memory_projects (account_id, memory_id, project_id) VALUES (%s, %s, %s)",
                       (context.account_id, memory_id, payload.project_id))
        row = db.execute(f"SELECT {MEMORY_COLUMNS} FROM memories m WHERE m.id = %s", (memory_id,)).fetchone()
    context.record([memory_id])
    return {"data": row, "error": None}
