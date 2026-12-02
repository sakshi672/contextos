"""Privacy: redaction before data leaves, the provider-call record, memory redaction, and the privacy center."""

import hashlib
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .auth import current_session, write_session
from .database import connection
from .secret_scan import redact, scan

router = APIRouter(prefix="/v1", tags=["privacy"])


def redact_outgoing(text: str) -> tuple[str, int]:
    """Text as it may be sent to an AI provider: likely secrets replaced, plus how many were found."""
    findings = scan(text)
    return (redact(text), len(findings)) if findings else (text, 0)


def record_provider_call(account_id, purpose: str, model: str, tokens: int | None, redactions: int, memory_ids=()) -> None:
    from .ai_provider import provider_name
    with connection() as db:
        db.execute("""INSERT INTO ai_provider_calls (id, account_id, purpose, provider, model, tokens, redactions, memory_ids)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (uuid.uuid4(), account_id, purpose, provider_name(), model or "unknown", tokens, redactions,
             list({str(value) for value in memory_ids})))


class PreferencesUpdate(BaseModel):
    redact_on_capture: bool


@router.get("/account/preferences")
def get_preferences(session: dict = Depends(current_session)) -> dict:
    with connection() as db:
        row = db.execute("SELECT redact_on_capture FROM account_preferences WHERE account_id = %s",
                         (session["account_id"],)).fetchone()
    return {"data": {"redact_on_capture": bool(row and row["redact_on_capture"])}, "error": None}


@router.put("/account/preferences")
def put_preferences(payload: PreferencesUpdate, session: dict = Depends(write_session)) -> dict:
    with connection() as db:
        db.execute("""INSERT INTO account_preferences (account_id, redact_on_capture) VALUES (%s, %s)
            ON CONFLICT (account_id) DO UPDATE SET redact_on_capture = EXCLUDED.redact_on_capture, updated_at = now()""",
            (session["account_id"], payload.redact_on_capture))
    return {"data": {"redact_on_capture": payload.redact_on_capture}, "error": None}


def _active_text(db, account_id, memory_id):
    memory = db.execute("SELECT user_note FROM memories WHERE id = %s AND account_id = %s", (memory_id, account_id)).fetchone()
    if memory is None:
        raise HTTPException(404, detail="Memory not found")
    content = db.execute("""SELECT id, version, provenance, body, processor_version, status FROM memory_contents
        WHERE memory_id = %s AND account_id = %s AND is_active AND provenance IN ('source', 'user', 'extracted')
        ORDER BY version DESC LIMIT 1""", (memory_id, account_id)).fetchone()
    return memory, content


@router.get("/memories/{memory_id}/secrets")
def memory_secrets(memory_id: uuid.UUID, session: dict = Depends(current_session)) -> dict:
    """Likely secrets in a memory's saved text and note (masked excerpts only)."""
    with connection() as db:
        memory, content = _active_text(db, session["account_id"], memory_id)
    strip = lambda items, field: [{"field": field, "kind": item["kind"], "excerpt": item["excerpt"]} for item in items]
    findings = strip(scan(content["body"]), "saved_text") if content else []
    findings += strip(scan(memory["user_note"]), "note")
    return {"data": {"findings": findings, "can_redact_saved_text": any(item["field"] == "saved_text" for item in findings)},
            "error": None}


@router.post("/memories/{memory_id}/redact")
def redact_memory(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    """Make a redacted copy of the saved text the active version. The earlier version (and any original
    file) is kept unchanged, so this can be reviewed; notes are edited by the user directly."""
    account_id = session["account_id"]
    with connection() as db:
        db.execute("SELECT 1 FROM memories WHERE id = %s AND account_id = %s FOR UPDATE", (memory_id, account_id))
        _, content = _active_text(db, account_id, memory_id)
        if content is None or not scan(content["body"]):
            raise HTTPException(409, detail="No likely secrets in the saved text")
        body = redact(content["body"])
        latest = db.execute("""SELECT max(version) AS v FROM memory_contents WHERE memory_id = %s AND account_id = %s
            AND provenance = %s""", (memory_id, account_id, content["provenance"])).fetchone()["v"]
        db.execute("UPDATE memory_contents SET is_active = false WHERE id = %s", (content["id"],))
        new_id = uuid.uuid4()
        db.execute("""INSERT INTO memory_contents (id, account_id, memory_id, version, provenance, body, content_sha256,
            processor_version, status, is_active) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, true)""",
            (new_id, account_id, memory_id, latest + 1, content["provenance"], body,
             hashlib.sha256(body.encode("utf-8")).hexdigest(), "redacted-by-user", content["status"]))
        # Keep page structure (PDF pages) with redacted passage text; offsets no longer apply.
        for passage in db.execute("""SELECT ordinal, body, page_number, section_label FROM content_passages
                WHERE content_id = %s ORDER BY ordinal""", (content["id"],)).fetchall():
            db.execute("""INSERT INTO content_passages (id, account_id, memory_id, content_id, ordinal, body, page_number, section_label)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""", (uuid.uuid4(), account_id, memory_id, new_id, passage["ordinal"],
                redact(passage["body"]), passage["page_number"], passage["section_label"]))
        db.execute("UPDATE memories SET updated_at = now() WHERE id = %s", (memory_id,))
    return {"data": {"redacted": True, "version": latest + 1, "previous_version_kept": content["version"]}, "error": None}


@router.get("/privacy/summary")
def privacy_summary(session: dict = Depends(current_session)) -> dict:
    account_id = session["account_id"]
    with connection() as db:
        by_type = db.execute("""SELECT memory_type, kind, count(*) AS n FROM memories WHERE account_id = %s
            GROUP BY memory_type, kind ORDER BY n DESC, memory_type, kind""", (account_id,)).fetchall()
        files = db.execute("""SELECT count(*) AS files, coalesce(sum(byte_size), 0) AS bytes FROM memory_assets
            WHERE account_id = %s AND storage_state = 'stored'""", (account_id,)).fetchone()
        derived = db.execute("""SELECT (SELECT count(*) FROM memory_embeddings WHERE account_id = %s) AS memory_vectors,
            (SELECT count(*) FROM passage_embeddings WHERE account_id = %s) AS passage_vectors,
            (SELECT count(*) FROM ai_artifacts WHERE account_id = %s) AS cached_answers,
            (SELECT count(*) FROM context_packets WHERE account_id = %s) AS context_packets,
            (SELECT count(*) FROM memory_sessions WHERE account_id = %s) AS work_sessions""",
            (account_id,) * 5).fetchone()
        usage = db.execute("""SELECT month, used_tokens, reserved_tokens FROM ai_usage WHERE account_id = %s
            ORDER BY month DESC LIMIT 12""", (account_id,)).fetchall()
        calls = db.execute("""SELECT date_trunc('month', at)::date AS month, provider, purpose, count(*) AS calls,
                coalesce(sum(tokens), 0) AS tokens, sum(redactions) AS redactions
            FROM ai_provider_calls WHERE account_id = %s GROUP BY 1, 2, 3 ORDER BY 1 DESC, 2, 3""", (account_id,)).fetchall()
        sent = db.execute("""SELECT m.id, m.title, max(c.at) AS last_sent, count(*) AS times
            FROM ai_provider_calls c CROSS JOIN LATERAL unnest(c.memory_ids) AS sent(memory_id)
            JOIN memories m ON m.id = sent.memory_id AND m.account_id = c.account_id
            WHERE c.account_id = %s GROUP BY m.id, m.title ORDER BY last_sent DESC LIMIT 50""", (account_id,)).fetchall()
        tokens = db.execute("""SELECT id, name, client_kind, scopes, project_ids, expires_at, last_used_at,
            (SELECT count(*) FROM token_access_log l WHERE l.token_id = t.id) AS requests
            FROM api_tokens t WHERE account_id = %s AND revoked_at IS NULL AND expires_at > now()
            ORDER BY last_used_at DESC NULLS LAST, created_at DESC""", (account_id,)).fetchall()
        extension = db.execute("""SELECT count(*) AS n FROM extension_credentials WHERE account_id = %s
            AND revoked_at IS NULL AND expires_at > now()""", (account_id,)).fetchone()["n"]
        access = db.execute("""SELECT l.at, l.method, l.route, l.status_code, t.name AS token_name, t.client_kind,
                cardinality(l.memory_ids) AS memory_count
            FROM token_access_log l JOIN api_tokens t ON t.id = l.token_id
            WHERE l.account_id = %s ORDER BY l.at DESC LIMIT 25""", (account_id,)).fetchall()
        ai = db.execute("SELECT enabled, monthly_token_limit, consented_at FROM ai_preferences WHERE account_id = %s",
                        (account_id,)).fetchone()
        prefs = db.execute("SELECT redact_on_capture FROM account_preferences WHERE account_id = %s", (account_id,)).fetchone()
    return {"data": {
        "stored": {"by_type": by_type, "original_files": files["files"], "original_bytes": files["bytes"], "derived": derived},
        "ai": {"enabled": bool(ai and ai["enabled"]), "monthly_token_limit": ai["monthly_token_limit"] if ai else 0,
               "consented_at": ai["consented_at"] if ai else None, "usage": usage, "provider_calls": calls,
               "memories_sent": sent},
        "access": {"tokens": tokens, "extension_connections": extension, "recent_requests": access},
        "redact_on_capture": bool(prefs and prefs["redact_on_capture"]),
        "notes": ["Data is stored on this Context OS server; nothing is synchronised to other devices.",
                  "The desktop app's private mode pauses all capture on that device."],
    }, "error": None}
