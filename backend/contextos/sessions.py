"""Work sessions (explicit checkpoints) and a deterministic Resume reconstruction (vision §33-35).

A checkpoint is something the user writes: objective, why, what is done, open questions,
problems, next steps, and resources. Nothing is collected automatically. Resume answers the
§34 questions from the latest session plus project memories, citing every item.
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .api_tokens import TokenContext, token_session
from .auth import current_session, write_session
from .database import connection
from .memories import FIELDS, delete_memory

router = APIRouter(prefix="/v1", tags=["sessions"])
Reason = Literal["meeting", "task_switch", "end_of_day", "break", "project_switch", "other"]
ResourceKind = Literal["url", "file", "folder", "document", "ai_conversation", "workspace"]
Role = Literal["worked_on", "decided", "referenced"]
LISTS = ("completed", "open_questions", "unresolved_problems", "next_steps")
SESSION_COLUMNS = ("s.project_id, s.objective, s.purpose, s.started_at, s.ended_at, s.checkpoint_reason, s.summary, "
                   "s.completed, s.open_questions, s.unresolved_problems, s.next_steps, s.updated_at AS session_updated_at")


class Resource(BaseModel):
    kind: ResourceKind
    value: str = Field(min_length=1, max_length=4000)
    title: str = Field(default="", max_length=240)


class MemoryLink(BaseModel):
    memory_id: uuid.UUID
    role: Role = "referenced"


class Checkpoint(BaseModel):
    objective: str = Field(min_length=1, max_length=2000)
    purpose: str = Field(default="", max_length=4000)
    project_id: uuid.UUID | None = None
    checkpoint_reason: Reason = "other"
    summary: str = Field(default="", max_length=20000)
    completed: list[str] = Field(default_factory=list, max_length=100)
    open_questions: list[str] = Field(default_factory=list, max_length=100)
    unresolved_problems: list[str] = Field(default_factory=list, max_length=100)
    next_steps: list[str] = Field(default_factory=list, max_length=100)
    resources: list[Resource] = Field(default_factory=list, max_length=100)
    memory_links: list[MemoryLink] = Field(default_factory=list, max_length=100)
    started_at: datetime | None = None
    end_session: bool = True


class SessionPatch(BaseModel):
    objective: str | None = Field(default=None, min_length=1, max_length=2000)
    purpose: str | None = Field(default=None, max_length=4000)
    checkpoint_reason: Reason | None = None
    summary: str | None = Field(default=None, max_length=20000)
    completed: list[str] | None = Field(default=None, max_length=100)
    open_questions: list[str] | None = Field(default=None, max_length=100)
    unresolved_problems: list[str] | None = Field(default=None, max_length=100)
    next_steps: list[str] | None = Field(default=None, max_length=100)
    resources: list[Resource] | None = Field(default=None, max_length=100)
    memory_links: list[MemoryLink] | None = Field(default=None, max_length=100)


def _clean(values: list[str]) -> list[str]:
    cleaned = [value.strip() for value in values if value.strip()]
    if any(len(value) > 2000 for value in cleaned):
        raise HTTPException(422, detail="Each item can be up to 2000 characters")
    return cleaned


def _resources(db, account_id, session_id, resources: list[Resource]) -> None:
    db.execute("DELETE FROM session_resources WHERE session_id = %s AND account_id = %s", (session_id, account_id))
    for ordinal, resource in enumerate(resources):
        value = resource.value.strip()
        if resource.kind in ("url", "ai_conversation") and not value.lower().startswith(("http://", "https://")):
            raise HTTPException(422, detail="Links must start with http:// or https://")
        db.execute("""INSERT INTO session_resources (id, account_id, session_id, kind, value, title, ordinal)
            VALUES (%s, %s, %s, %s, %s, %s, %s)""", (uuid.uuid4(), account_id, session_id, resource.kind, value,
                                                     resource.title.strip(), ordinal))


def _links(db, account_id, session_id, links: list[MemoryLink]) -> None:
    db.execute("DELETE FROM session_memories WHERE session_id = %s AND account_id = %s", (session_id, account_id))
    ids = list({link.memory_id for link in links})
    if ids:
        owned = db.execute("SELECT id FROM memories WHERE account_id = %s AND id = ANY(%s)", (account_id, ids)).fetchall()
        if len(owned) != len(ids):
            raise HTTPException(404, detail="Memory not found")
    for link in links:
        if link.memory_id == session_id:
            raise HTTPException(422, detail="A session cannot link to itself")
        db.execute("""INSERT INTO session_memories (account_id, session_id, memory_id, role) VALUES (%s, %s, %s, %s)
            ON CONFLICT DO NOTHING""", (account_id, session_id, link.memory_id, link.role))


def load_session(db, account_id, session_id) -> dict | None:
    memory_columns = ", ".join("m." + name.strip() for name in FIELDS.split(","))
    row = db.execute(f"""SELECT {memory_columns}, {SESSION_COLUMNS}, p.name AS project_name
        FROM memories m JOIN memory_sessions s ON s.memory_id = m.id AND s.account_id = m.account_id
        LEFT JOIN projects p ON p.id = s.project_id AND p.account_id = s.account_id
        WHERE m.id = %s AND m.account_id = %s""", (session_id, account_id)).fetchone()
    if row is None:
        return None
    row["resources"] = db.execute("""SELECT id, kind, value, title, ordinal FROM session_resources
        WHERE session_id = %s AND account_id = %s ORDER BY ordinal""", (session_id, account_id)).fetchall()
    row["memory_links"] = db.execute("""SELECT sm.memory_id, sm.role, m.title, m.memory_type, m.currency FROM session_memories sm
        JOIN memories m ON m.id = sm.memory_id AND m.account_id = sm.account_id
        WHERE sm.session_id = %s AND sm.account_id = %s ORDER BY sm.role, m.title""", (session_id, account_id)).fetchall()
    return row


def create_checkpoint(account_id, payload: Checkpoint, restrict_ids=None, source: str = "web") -> dict:
    objective = payload.objective.strip()
    if not objective:
        raise HTTPException(422, detail="Say what you were working on")
    if restrict_ids is not None and (payload.project_id is None or payload.project_id not in restrict_ids):
        raise HTTPException(403, detail="This token can only save sessions in its projects")
    started = payload.started_at or datetime.now(timezone.utc)
    if started > datetime.now(timezone.utc):
        raise HTTPException(422, detail="A session cannot start in the future")
    lists = {key: _clean(getattr(payload, key)) for key in LISTS}
    memory_id = uuid.uuid4()
    with connection() as db:
        if payload.project_id and not db.execute("SELECT 1 FROM projects WHERE id = %s AND account_id = %s FOR SHARE",
                                                 (payload.project_id, account_id)).fetchone():
            raise HTTPException(404, detail="Project not found")
        db.execute("""INSERT INTO memories (id, account_id, kind, title, captured_at, status, user_note, memory_type, capture_method,
            capture_context) VALUES (%s, %s, 'note', %s, now(), 'ready', %s, 'session', %s, %s)""",
            (memory_id, account_id, objective[:240], payload.summary.strip(), "desktop" if source == "desktop" else "browser",
             json.dumps({"source": source}) if source != "web" else None))
        db.execute("""INSERT INTO memory_sessions (memory_id, account_id, project_id, objective, purpose, started_at, ended_at,
            checkpoint_reason, summary, completed, open_questions, unresolved_problems, next_steps)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (memory_id, account_id, payload.project_id, objective, payload.purpose.strip(), started,
             datetime.now(timezone.utc) if payload.end_session else None, payload.checkpoint_reason, payload.summary.strip(),
             *(json.dumps(lists[key]) for key in LISTS)))
        if payload.project_id:
            db.execute("INSERT INTO memory_projects (account_id, memory_id, project_id) VALUES (%s, %s, %s)",
                       (account_id, memory_id, payload.project_id))
        _resources(db, account_id, memory_id, payload.resources)
        _links(db, account_id, memory_id, payload.memory_links)
        return load_session(db, account_id, memory_id)


def latest_session(db, account_id, project_id, restrict_ids=None, before=None) -> dict | None:
    clause, params = "", ()
    if project_id:
        clause += " AND s.project_id = %s"
        params += (project_id,)
    if restrict_ids is not None:
        clause += " AND s.project_id = ANY(%s::uuid[])"
        params += ([str(value) for value in restrict_ids],)
    if before is not None:
        clause += " AND (s.started_at, s.memory_id) < (%s, %s)"
        params += before
    return db.execute(f"""SELECT s.memory_id, s.started_at FROM memory_sessions s WHERE s.account_id = %s{clause}
        ORDER BY s.started_at DESC, s.memory_id DESC LIMIT 1""", (account_id, *params)).fetchone()


def resume(db, account_id, project_id=None, restrict_ids=None) -> dict:
    """Deterministic reconstruction of where the user left off; every item names its source."""
    found = latest_session(db, account_id, project_id, restrict_ids)
    if found is None:
        raise HTTPException(404, detail="No work sessions yet. Save a checkpoint first.")
    session = load_session(db, account_id, found["memory_id"])
    previous = latest_session(db, account_id, session["project_id"], restrict_ids, (found["started_at"], found["memory_id"]))
    cite_session = {"type": "session", "id": session["id"], "title": session["title"]}
    as_items = lambda values: [{"text": value, "source": cite_session} for value in values]
    project = session["project_id"]
    decisions, unresolved, new_memories = [], [], []
    linked_decided = {str(link["memory_id"]) for link in session["memory_links"] if link["role"] == "decided"}
    if project:
        since = previous["started_at"] if previous else None
        rows = db.execute("""SELECT m.id, m.title, d.statement, d.status, greatest(m.updated_at, d.updated_at) AS changed_at
            FROM memories m JOIN memory_decisions d ON d.memory_id = m.id AND d.account_id = m.account_id
            JOIN memory_projects mp ON mp.memory_id = m.id AND mp.account_id = m.account_id AND mp.project_id = %s
            WHERE m.account_id = %s AND d.status = 'confirmed' AND m.currency = 'current'
              AND (%s::timestamptz IS NULL OR greatest(m.updated_at, d.updated_at) >= %s::timestamptz OR m.id = ANY(%s::uuid[]))
            ORDER BY changed_at DESC, m.id""", (project, account_id, since, since, list(linked_decided))).fetchall()
        decisions = [{"text": row["statement"], "changed_at": row["changed_at"],
                      "why": "decided during this session" if str(row["id"]) in linked_decided else
                             ("confirmed or changed since the previous session" if since else "confirmed in this project"),
                      "source": {"type": "memory", "id": row["id"], "title": row["title"]}} for row in rows]
        rows = db.execute("""SELECT m.id, m.title, m.memory_type FROM memories m
            JOIN memory_projects mp ON mp.memory_id = m.id AND mp.account_id = m.account_id AND mp.project_id = %s
            WHERE m.account_id = %s AND m.open_state = 'open' ORDER BY m.created_at DESC, m.id LIMIT 20""",
            (project, account_id)).fetchall()
        unresolved = [{"text": row["title"], "kind": row["memory_type"],
                       "source": {"type": "memory", "id": row["id"], "title": row["title"]}} for row in rows]
        rows = db.execute("""SELECT m.id, m.title, m.memory_type, m.captured_at FROM memories m
            JOIN memory_projects mp ON mp.memory_id = m.id AND mp.account_id = m.account_id AND mp.project_id = %s
            WHERE m.account_id = %s AND m.captured_at > %s AND m.id <> %s ORDER BY m.captured_at DESC, m.id LIMIT 20""",
            (project, account_id, session["ended_at"] or session["started_at"], session["id"])).fetchall()
        new_memories = [{"text": row["title"], "kind": row["memory_type"], "captured_at": row["captured_at"],
                         "source": {"type": "memory", "id": row["id"], "title": row["title"]}} for row in rows]
    else:
        for link in session["memory_links"]:
            if link["role"] == "decided":
                decisions.append({"text": link["title"], "why": "decided during this session",
                                  "source": {"type": "memory", "id": link["memory_id"], "title": link["title"]}})
    earlier = db.execute("""SELECT s.memory_id AS id, s.objective, s.started_at, s.ended_at FROM memory_sessions s
        WHERE s.account_id = %s AND s.project_id IS NOT DISTINCT FROM %s AND s.memory_id <> %s
        ORDER BY s.started_at DESC, s.memory_id DESC LIMIT 5""", (account_id, project, session["id"])).fetchall()
    return {
        "session": session,
        "working_on": {"text": session["objective"], "project": session["project_name"], "started_at": session["started_at"],
                       "ended_at": session["ended_at"], "checkpoint_reason": session["checkpoint_reason"], "source": cite_session},
        "why": as_items([session["purpose"]] if session["purpose"] else []),
        "summary": as_items([session["summary"]] if session["summary"] else []),
        "completed": as_items(session["completed"]),
        "problems": as_items(session["unresolved_problems"]),
        "decisions": decisions,
        "unresolved": as_items(session["open_questions"]) + unresolved,
        "resources": [{"kind": resource["kind"], "value": resource["value"], "title": resource["title"] or resource["value"],
                       "openable": resource["kind"] in ("url", "ai_conversation"), "source": cite_session}
                      for resource in session["resources"]]
                     + [{"kind": "memory", "value": str(link["memory_id"]), "title": link["title"], "openable": False,
                         "role": link["role"], "source": {"type": "memory", "id": link["memory_id"], "title": link["title"]}}
                        for link in session["memory_links"] if link["role"] != "decided"],
        "next_steps": as_items(session["next_steps"]),
        "new_since": new_memories,
        "earlier_sessions": earlier,
        "note": "Rebuilt from what you saved. Context OS does not restore application state or unsaved work.",
    }


# Web-session endpoints ---------------------------------------------------------------------

@router.post("/sessions", status_code=201)
def create_session(payload: Checkpoint, session: dict = Depends(write_session)) -> dict:
    return {"data": create_checkpoint(session["account_id"], payload), "error": None}


@router.get("/sessions")
def list_sessions(session: dict = Depends(current_session), project_id: uuid.UUID | None = None,
                  status: Literal["all", "open", "ended"] = "all", limit: int = Query(default=50, ge=1, le=100)) -> dict:
    clause, params = "", ()
    if project_id:
        clause += " AND s.project_id = %s"
        params += (project_id,)
    if status != "all":
        clause += " AND s.ended_at IS NULL" if status == "open" else " AND s.ended_at IS NOT NULL"
    with connection() as db:
        rows = db.execute(f"""SELECT s.memory_id AS id, s.project_id, p.name AS project_name, s.objective, s.started_at,
                s.ended_at, s.checkpoint_reason, jsonb_array_length(s.next_steps) AS next_step_count,
                jsonb_array_length(s.open_questions) AS open_question_count
            FROM memory_sessions s LEFT JOIN projects p ON p.id = s.project_id AND p.account_id = s.account_id
            WHERE s.account_id = %s{clause} ORDER BY s.started_at DESC, s.memory_id DESC LIMIT %s""",
            (session["account_id"], *params, limit)).fetchall()
    return {"data": {"items": rows}, "error": None}


@router.get("/sessions/resume")
def resume_web(session: dict = Depends(current_session), project_id: uuid.UUID | None = None) -> dict:
    with connection() as db:
        if project_id and not db.execute("SELECT 1 FROM projects WHERE id = %s AND account_id = %s",
                                         (project_id, session["account_id"])).fetchone():
            raise HTTPException(404, detail="Project not found")
        result = resume(db, session["account_id"], project_id)
    return {"data": result, "error": None}


@router.get("/sessions/{session_id}")
def get_session(session_id: uuid.UUID, session: dict = Depends(current_session)) -> dict:
    with connection() as db:
        row = load_session(db, session["account_id"], session_id)
    if row is None:
        raise HTTPException(404, detail="Session not found")
    return {"data": row, "error": None}


@router.patch("/sessions/{session_id}")
def update_session(session_id: uuid.UUID, payload: SessionPatch, session: dict = Depends(write_session)) -> dict:
    if not payload.model_fields_set:
        raise HTTPException(422, detail="No changes supplied")
    account_id = session["account_id"]
    with connection() as db:
        if not db.execute("SELECT 1 FROM memory_sessions WHERE memory_id = %s AND account_id = %s FOR UPDATE",
                          (session_id, account_id)).fetchone():
            raise HTTPException(404, detail="Session not found")
        values = {}
        for key in ("objective", "purpose", "summary", "checkpoint_reason"):
            value = getattr(payload, key)
            if value is not None:
                values[key] = value.strip() if isinstance(value, str) else value
        if "objective" in values and not values["objective"]:
            raise HTTPException(422, detail="Say what you were working on")
        for key in LISTS:
            if getattr(payload, key) is not None:
                values[key] = json.dumps(_clean(getattr(payload, key)))
        if values:
            assignments = ", ".join(f"{key} = %s" for key in values)
            db.execute(f"UPDATE memory_sessions SET {assignments}, updated_at = now() WHERE memory_id = %s AND account_id = %s",
                       (*values.values(), session_id, account_id))
            db.execute("""UPDATE memories SET title = left(s.objective, 240), user_note = s.summary, updated_at = now()
                FROM memory_sessions s WHERE memories.id = s.memory_id AND s.memory_id = %s AND s.account_id = %s""",
                (session_id, account_id))
        if payload.resources is not None:
            _resources(db, account_id, session_id, payload.resources)
        if payload.memory_links is not None:
            _links(db, account_id, session_id, payload.memory_links)
        row = load_session(db, account_id, session_id)
    return {"data": row, "error": None}


@router.post("/sessions/{session_id}/end")
def end_session(session_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    with connection() as db:
        updated = db.execute("""UPDATE memory_sessions SET ended_at = COALESCE(ended_at, greatest(now(), started_at)),
            updated_at = now() WHERE memory_id = %s AND account_id = %s RETURNING memory_id""",
            (session_id, session["account_id"])).fetchone()
        if updated is None:
            raise HTTPException(404, detail="Session not found")
        row = load_session(db, session["account_id"], session_id)
    return {"data": row, "error": None}


@router.delete("/sessions/{session_id}")
def delete_session(session_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    with connection() as db:
        if not db.execute("SELECT 1 FROM memory_sessions WHERE memory_id = %s AND account_id = %s",
                          (session_id, session["account_id"])).fetchone():
            raise HTTPException(404, detail="Session not found")
    return delete_memory(session_id, session)


# Token endpoints (desktop palette) ------------------------------------------------------------

@router.post("/token/sessions", status_code=201)
def token_checkpoint(payload: Checkpoint, context: TokenContext = Depends(token_session("capture"))) -> dict:
    row = create_checkpoint(context.account_id, payload, context.project_ids, source="desktop")
    context.record([row["id"]])
    return {"data": row, "error": None}


@router.get("/token/sessions/resume")
def token_resume(project_id: uuid.UUID | None = None, context: TokenContext = Depends(token_session("read"))) -> dict:
    with connection() as db:
        result = resume(db, context.account_id, project_id, context.project_ids)
    cited = {item["source"]["id"] for key in ("decisions", "unresolved", "resources", "new_since")
             for item in result[key] if item["source"]["type"] == "memory"}
    context.record([result["session"]["id"], *cited])
    return {"data": result, "error": None}
