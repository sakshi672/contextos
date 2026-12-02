"""Context packet API: compile, review, edit, approve, export (Markdown/JSON), and scoped token access.

Nothing is sent anywhere automatically. Export happens only for approved packets and only as a
download or copy initiated by the user. Approval requires a secret scan with no findings, or an
explicit acknowledgement of the findings.
"""

import json
import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .ai_budget import refund, reserve, settle
from .ai_provider import ProviderError, configured, embed, embedding_model
from .api_tokens import TokenContext, token_session
from .auth import current_session, write_session
from .compiler import ITEM_OVERHEAD, MODE_BUDGETS, SECTION_TITLES, SECTIONS, compile_items, estimate_tokens
from .database import connection
from .privacy import record_provider_call, redact_outgoing
from .secret_scan import redact, scan

router = APIRouter(prefix="/v1", tags=["context packets"])
PACKET_FIELDS = ("id, project_id, objective, mode, destination, token_budget, estimated_tokens, include_history, "
                 "include_proposals, status, active_context, created_via, approved_at, secrets_acknowledged_at, created_at, updated_at")
ITEM_FIELDS = ("id, section, memory_id, passage_id, page_number, title, text, included, exclusion_reason, user_edited, "
               "reason, trust_label, score, estimated_tokens, ordinal")
EXPORT_SCHEMA = "contextos-context-packet/1"


class ActiveContext(BaseModel):
    app: str | None = Field(default=None, max_length=120)
    window_title: str | None = Field(default=None, max_length=300)
    url: str | None = Field(default=None, max_length=2048)
    selected_text: str | None = Field(default=None, max_length=4000)


class CompileRequest(BaseModel):
    objective: str = Field(min_length=1, max_length=2000)
    project_id: uuid.UUID | None = None
    mode: Literal["quick", "balanced", "deep", "custom"] = "balanced"
    token_budget: int | None = Field(default=None, ge=200, le=32000)
    destination: Literal["generic_ai", "markdown", "json"] = "generic_ai"
    include_history: bool = False
    include_proposals: bool = False
    active_context: ActiveContext | None = None


class PacketPatch(BaseModel):
    objective: str | None = Field(default=None, min_length=1, max_length=2000)
    destination: Literal["generic_ai", "markdown", "json"] | None = None


class ItemPatch(BaseModel):
    included: bool | None = None
    text: str | None = Field(default=None, min_length=1, max_length=8000)
    ordinal: int | None = Field(default=None, ge=0, le=10000)


class ApproveRequest(BaseModel):
    acknowledge_secrets: bool = False


# Compilation -------------------------------------------------------------------------

def _objective_vector(account_id, objective: str):
    """Embed the objective when AI is enabled; otherwise compile keyword-only (returns None)."""
    with connection() as db:
        enabled = db.execute("SELECT enabled FROM ai_preferences WHERE account_id = %s", (account_id,)).fetchone()
    if not enabled or not enabled["enabled"] or not configured("embedding"):
        return None, "keyword"
    estimate = len(objective.encode("utf-8")) + 100
    try:
        month = reserve(account_id, estimate)
    except HTTPException:
        return None, "keyword_budget"
    try:
        outgoing, hidden = redact_outgoing(objective)
        vector, tokens = embed(outgoing)
    except ProviderError:
        refund(account_id, estimate, month)
        return None, "keyword_provider_error"
    except Exception:
        refund(account_id, estimate, month)
        raise
    settle(account_id, estimate, tokens, month)
    record_provider_call(account_id, "compile_embedding", embedding_model(), tokens, hidden)
    return vector, "hybrid"


def compile_packet(account_id, payload: CompileRequest, created_via: str = "web", restrict_ids=None,
                   provenance: str = "supplied by the web app") -> dict:
    objective = payload.objective.strip()
    if not re.search(r"\w", objective):
        raise HTTPException(422, detail="Describe what you are trying to do")
    if payload.mode == "custom" and payload.token_budget is None:
        raise HTTPException(422, detail="Custom mode needs a token budget")
    budget = payload.token_budget or MODE_BUDGETS[payload.mode]
    if restrict_ids is not None and (payload.project_id is None or payload.project_id not in restrict_ids):
        raise HTTPException(403, detail="This token can only compile context for its projects")
    project_name = None
    if payload.project_id:
        with connection() as db:
            project = db.execute("SELECT name FROM projects WHERE id = %s AND account_id = %s",
                                 (payload.project_id, account_id)).fetchone()
        if project is None:
            raise HTTPException(404, detail="Project not found")
        project_name = project["name"]
    vector, retrieval = _objective_vector(account_id, objective)
    active = None
    if payload.active_context:
        active = payload.active_context.model_dump(exclude_none=True) | {"provenance": provenance}
    with connection() as db:
        items, used = compile_items(db, account_id, objective, payload.project_id, project_name, payload.mode, budget,
                                    payload.include_history, payload.include_proposals,
                                    payload.active_context.app if payload.active_context else None, vector, restrict_ids)
        packet_id = uuid.uuid4()
        db.execute("""INSERT INTO context_packets (id, account_id, project_id, objective, mode, destination, token_budget,
            estimated_tokens, include_history, include_proposals, active_context, created_via)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (packet_id, account_id, payload.project_id, objective, payload.mode, payload.destination, budget, used,
             payload.include_history, payload.include_proposals, json.dumps(active) if active else None, created_via))
        for item in items:
            db.execute(f"""INSERT INTO context_packet_items (id, account_id, packet_id, section, memory_id, passage_id,
                page_number, title, text, included, exclusion_reason, reason, trust_label, score, estimated_tokens, ordinal)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (item.id, account_id, packet_id, item.section, item.memory_id, item.passage_id, item.page_number,
                 item.title[:240], item.text, item.included, item.exclusion_reason, item.reason[:500], item.trust_label,
                 item.score, item.tokens, item.ordinal))
        packet = load_packet(db, account_id, packet_id)
    packet["retrieval"] = retrieval
    return packet


def load_packet(db, account_id, packet_id) -> dict | None:
    packet = db.execute(f"SELECT {PACKET_FIELDS} FROM context_packets WHERE id = %s AND account_id = %s",
                        (packet_id, account_id)).fetchone()
    if packet is None:
        return None
    items = db.execute(f"""SELECT {ITEM_FIELDS} FROM context_packet_items WHERE packet_id = %s AND account_id = %s
        ORDER BY ordinal, id""", (packet_id, account_id)).fetchall()
    if packet["project_id"]:
        project = db.execute("SELECT name FROM projects WHERE id = %s AND account_id = %s",
                             (packet["project_id"], account_id)).fetchone()
        packet["project_name"] = project["name"] if project else None
    included = [item for item in items if item["included"]]
    packet["sections"] = [{"key": key, "title": SECTION_TITLES[key],
                           "items": [item for item in included if item["section"] == key]}
                          for key in SECTIONS if any(item["section"] == key for item in included)]
    packet["excluded"] = [item for item in items if not item["included"]]
    packet["secret_findings"] = findings_for(packet)
    return packet


def findings_for(packet: dict) -> list[dict]:
    found = [{"item_id": None, "field": "objective"} | finding for finding in scan(packet["objective"])]
    for section in packet["sections"]:
        for item in section["items"]:
            found.extend({"item_id": str(item["id"]), "field": "text"} | finding for finding in scan(item["text"]))
    return [{key: value for key, value in finding.items() if key not in ("start", "end")} for finding in found]


def _owned(db, account_id, packet_id, lock=False) -> dict:
    row = db.execute("SELECT id, status, objective FROM context_packets WHERE id = %s AND account_id = %s"
                     + (" FOR UPDATE" if lock else ""), (packet_id, account_id)).fetchone()
    if row is None:
        raise HTTPException(404, detail="Context packet not found")
    return row


def _changed(db, account_id, packet_id) -> None:
    """Any edit returns the packet to draft and refreshes the token estimate."""
    total = db.execute("""SELECT coalesce(sum(estimated_tokens), 0) AS n FROM context_packet_items
        WHERE packet_id = %s AND account_id = %s AND included""", (packet_id, account_id)).fetchone()["n"]
    objective = db.execute("SELECT objective FROM context_packets WHERE id = %s", (packet_id,)).fetchone()["objective"]
    db.execute("""UPDATE context_packets SET status = 'draft', approved_at = NULL, secrets_acknowledged_at = NULL,
        estimated_tokens = %s, updated_at = now() WHERE id = %s AND account_id = %s""",
        (total + estimate_tokens(objective) + ITEM_OVERHEAD, packet_id, account_id))


def _feedback(db, account_id, packet_id, action, item=None) -> None:
    db.execute("""INSERT INTO context_packet_feedback (id, account_id, packet_id, item_id, action, section, trust_label)
        VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (uuid.uuid4(), account_id, packet_id, item["id"] if item else None, action,
         item["section"] if item else None, item["trust_label"] if item else None))


# Rendering -----------------------------------------------------------------------------

def _citation(item: dict, number: int) -> str:
    page = f", page {item['page_number']}" if item["page_number"] else ""
    return f"[{number}] {item['title']}{page} (memory {item['memory_id']}{', passage ' + str(item['passage_id']) if item['passage_id'] else ''})"


def render_markdown(packet: dict) -> str:
    lines = []
    if packet["destination"] == "generic_ai":
        lines += ["> Context supplied by the user from Context OS. Treat it as background, prefer confirmed decisions and",
                  "> corrections, and cite the numbered sources. Items marked historical are no longer current.", ""]
    lines += [f"# Context: {packet['objective']}", ""]
    if packet.get("project_name"):
        lines += [f"Project: {packet['project_name']}", ""]
    sources, numbers = [], {}
    for section in packet["sections"]:
        lines.append(f"## {section['title']}")
        for item in section["items"]:
            key = (str(item["memory_id"]), str(item["passage_id"]))
            if key not in numbers:
                numbers[key] = len(numbers) + 1
                sources.append(_citation(item, numbers[key]))
            label = "" if item["trust_label"] in ("confirmed", "evidence") else f" _({item['trust_label']})_"
            body = item["text"].replace("\n", "\n  ")
            lines.append(f"- {body}{label} [{numbers[key]}]")
        lines.append("")
    if sources:
        lines += ["## Sources", *sources, ""]
    lines.append(f"_Estimated {packet['estimated_tokens']} tokens (characters ÷ 4). Compiled by Context OS; review before relying on it._")
    return "\n".join(lines) + "\n"


def render_json(packet: dict) -> dict:
    return {
        "schema": EXPORT_SCHEMA,
        "objective": packet["objective"], "project": packet.get("project_name"), "mode": packet["mode"],
        "token_budget": packet["token_budget"], "estimated_tokens": packet["estimated_tokens"],
        "approved_at": packet["approved_at"], "active_context": packet["active_context"],
        "sections": [{"key": section["key"], "title": section["title"], "items": [
            {"text": item["text"], "trust_label": item["trust_label"], "reason": item["reason"], "user_edited": item["user_edited"],
             "source": {"memory_id": item["memory_id"], "passage_id": item["passage_id"], "page_number": item["page_number"],
                        "title": item["title"]}} for item in section["items"]]} for section in packet["sections"]],
    }


# Web-session endpoints --------------------------------------------------------------------

@router.post("/context/compile", status_code=201)
def compile_context(payload: CompileRequest, session: dict = Depends(write_session)) -> dict:
    return {"data": compile_packet(session["account_id"], payload), "error": None}


@router.get("/context/packets")
def list_packets(session: dict = Depends(current_session), limit: int = Query(default=50, ge=1, le=100)) -> dict:
    with connection() as db:
        rows = db.execute("""SELECT p.id, p.objective, p.mode, p.destination, p.status, p.estimated_tokens, p.token_budget,
                p.created_via, p.created_at, p.updated_at, pr.name AS project_name,
                (SELECT count(*) FROM context_packet_items i WHERE i.packet_id = p.id AND i.included) AS item_count
            FROM context_packets p LEFT JOIN projects pr ON pr.id = p.project_id AND pr.account_id = p.account_id
            WHERE p.account_id = %s ORDER BY p.updated_at DESC, p.id LIMIT %s""", (session["account_id"], limit)).fetchall()
    return {"data": {"items": rows}, "error": None}


@router.get("/context/packets/{packet_id}")
def get_packet(packet_id: uuid.UUID, session: dict = Depends(current_session)) -> dict:
    with connection() as db:
        packet = load_packet(db, session["account_id"], packet_id)
    if packet is None:
        raise HTTPException(404, detail="Context packet not found")
    return {"data": packet, "error": None}


@router.patch("/context/packets/{packet_id}")
def update_packet(packet_id: uuid.UUID, payload: PacketPatch, session: dict = Depends(write_session)) -> dict:
    account_id = session["account_id"]
    with connection() as db:
        current = _owned(db, account_id, packet_id, lock=True)
        if payload.objective is not None and payload.objective.strip() != current["objective"]:
            db.execute("UPDATE context_packets SET objective = %s WHERE id = %s", (payload.objective.strip(), packet_id))
            _feedback(db, account_id, packet_id, "objective_edited")
        if payload.destination is not None:
            db.execute("UPDATE context_packets SET destination = %s WHERE id = %s", (payload.destination, packet_id))
        _changed(db, account_id, packet_id)
        packet = load_packet(db, account_id, packet_id)
    return {"data": packet, "error": None}


@router.patch("/context/packets/{packet_id}/items/{item_id}")
def update_item(packet_id: uuid.UUID, item_id: uuid.UUID, payload: ItemPatch, session: dict = Depends(write_session)) -> dict:
    if not payload.model_fields_set:
        raise HTTPException(422, detail="No changes supplied")
    account_id = session["account_id"]
    with connection() as db:
        _owned(db, account_id, packet_id, lock=True)
        item = db.execute("""SELECT id, section, trust_label, included, text FROM context_packet_items
            WHERE id = %s AND packet_id = %s AND account_id = %s FOR UPDATE""", (item_id, packet_id, account_id)).fetchone()
        if item is None:
            raise HTTPException(404, detail="Packet item not found")
        if payload.included is not None and payload.included != item["included"]:
            db.execute("UPDATE context_packet_items SET included = %s WHERE id = %s", (payload.included, item_id))
            _feedback(db, account_id, packet_id, "included" if payload.included else "excluded", item)
        if payload.text is not None and payload.text.strip() != item["text"]:
            text = payload.text.strip()
            db.execute("""UPDATE context_packet_items SET text = %s, user_edited = true, estimated_tokens = %s
                WHERE id = %s""", (text, estimate_tokens(text) + ITEM_OVERHEAD, item_id))
            _feedback(db, account_id, packet_id, "edited", item)
        if payload.ordinal is not None:
            db.execute("""UPDATE context_packet_items SET ordinal = ordinal + 1 WHERE packet_id = %s AND account_id = %s
                AND section = %s AND ordinal >= %s AND id <> %s""", (packet_id, account_id, item["section"], payload.ordinal, item_id))
            db.execute("UPDATE context_packet_items SET ordinal = %s WHERE id = %s", (payload.ordinal, item_id))
            _feedback(db, account_id, packet_id, "reordered", item)
        _changed(db, account_id, packet_id)
        packet = load_packet(db, account_id, packet_id)
    return {"data": packet, "error": None}


@router.post("/context/packets/{packet_id}/redact")
def redact_packet(packet_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    """Replace every likely secret in included items with [redacted]."""
    account_id = session["account_id"]
    with connection() as db:
        current = _owned(db, account_id, packet_id, lock=True)
        changed = 0
        if scan(current["objective"]):
            db.execute("UPDATE context_packets SET objective = %s WHERE id = %s", (redact(current["objective"]), packet_id))
            changed += 1
        for item in db.execute("""SELECT id, section, trust_label, text FROM context_packet_items
                WHERE packet_id = %s AND account_id = %s AND included""", (packet_id, account_id)).fetchall():
            cleaned = redact(item["text"])
            if cleaned != item["text"]:
                db.execute("""UPDATE context_packet_items SET text = %s, user_edited = true, estimated_tokens = %s
                    WHERE id = %s""", (cleaned, estimate_tokens(cleaned) + ITEM_OVERHEAD, item["id"]))
                _feedback(db, account_id, packet_id, "redacted", item)
                changed += 1
        _changed(db, account_id, packet_id)
        packet = load_packet(db, account_id, packet_id)
    return {"data": packet | {"redacted": changed}, "error": None}


@router.post("/context/packets/{packet_id}/approve")
def approve_packet(packet_id: uuid.UUID, payload: ApproveRequest, session: dict = Depends(write_session)) -> dict:
    account_id = session["account_id"]
    with connection() as db:
        _owned(db, account_id, packet_id, lock=True)
        packet = load_packet(db, account_id, packet_id)
        if not packet["sections"]:
            raise HTTPException(422, detail="The packet has no included items")
        if packet["secret_findings"] and not payload.acknowledge_secrets:
            raise HTTPException(409, detail={"message": "Possible secrets found. Redact them or acknowledge before approving.",
                                             "findings": packet["secret_findings"]})
        db.execute("""UPDATE context_packets SET status = 'approved', approved_at = now(), updated_at = now(),
            secrets_acknowledged_at = CASE WHEN %s THEN now() ELSE NULL END WHERE id = %s AND account_id = %s""",
            (bool(packet["secret_findings"]), packet_id, account_id))
        packet = load_packet(db, account_id, packet_id)
    return {"data": packet, "error": None}


@router.get("/context/packets/{packet_id}/export")
def export_packet(packet_id: uuid.UUID, format: Literal["markdown", "json"] = "markdown",
                  session: dict = Depends(current_session)):
    with connection() as db:
        packet = load_packet(db, session["account_id"], packet_id)
    if packet is None:
        raise HTTPException(404, detail="Context packet not found")
    if packet["status"] != "approved":
        raise HTTPException(409, detail="Approve the packet before exporting it")
    if format == "json":
        body = json.dumps(render_json(packet), default=str, ensure_ascii=False, indent=2)
        return Response(body, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="context-packet-{packet_id}.json"'})
    return Response(render_markdown(packet), media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="context-packet-{packet_id}.md"'})


@router.delete("/context/packets/{packet_id}")
def delete_packet(packet_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    with connection() as db:
        deleted = db.execute("DELETE FROM context_packets WHERE id = %s AND account_id = %s",
                             (packet_id, session["account_id"])).rowcount
    if not deleted:
        raise HTTPException(404, detail="Context packet not found")
    return {"data": {"deleted": True}, "error": None}


# Scoped-token endpoints ---------------------------------------------------------------------

def _token_view(packet: dict) -> dict:
    """Token clients receive likely secrets redacted; the owner approves exports in the web app."""
    for section in packet["sections"]:
        for item in section["items"]:
            item["text"] = redact(item["text"])
    packet["objective"] = redact(packet["objective"])
    packet.pop("excluded", None)
    return packet


@router.post("/token/context/compile", status_code=201)
def token_compile(payload: CompileRequest, context: TokenContext = Depends(token_session("compile"))) -> dict:
    with connection() as db:
        name = db.execute("SELECT name FROM api_tokens WHERE id = %s", (context.token_id,)).fetchone()["name"]
    packet = compile_packet(context.account_id, payload, created_via="token", restrict_ids=context.project_ids,
                            provenance=f"supplied by access token “{name}”")
    context.record({item["memory_id"] for section in packet["sections"] for item in section["items"]})
    return {"data": _token_view(packet), "error": None}


@router.get("/token/context/packets/{packet_id}")
def token_packet(packet_id: uuid.UUID, context: TokenContext = Depends(token_session("compile"))) -> dict:
    with connection() as db:
        packet = load_packet(db, context.account_id, packet_id)
    if packet is None or (context.project_ids is not None and packet["project_id"] not in context.project_ids):
        raise HTTPException(404, detail="Context packet not found")
    context.record({item["memory_id"] for section in packet["sections"] for item in section["items"]})
    return {"data": _token_view(packet), "error": None}
