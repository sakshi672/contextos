"""Decision, correction, and preference memories with user confirmation.

Each typed memory is an ordinary `memories` row (kind 'note') plus one detail row.
AI-originated items start as proposals and are never authoritative until the user
confirms them. A temporary correction expires and is never turned into a preference.
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .auth import current_session, write_session
from .database import connection
from .memories import FIELDS, delete_memory

router = APIRouter(prefix="/v1", tags=["typed memories"])
MEMORY_COLUMNS = ", ".join("m." + field.strip() for field in FIELDS.split(","))
TABLES = {"decision": "memory_decisions", "correction": "memory_corrections", "preference": "memory_preferences"}
# Whether the item may currently guide retrieval and context compilation.
AUTHORITATIVE = {
    "decision": "d.status = 'confirmed'",
    "correction": "d.confirmation = 'confirmed' AND d.enabled AND (d.expires_at IS NULL OR d.expires_at > now())",
    "preference": ("d.confirmation = 'confirmed' AND d.enabled AND (d.effective_from IS NULL OR d.effective_from <= now()) "
                   "AND (d.effective_to IS NULL OR d.effective_to > now())"),
}

Origin = Literal["user", "reviewed_ai"]
Scope = Literal["global", "project", "application", "task", "temporary", "communication"]
PreferenceScope = Literal["global", "project", "application", "task", "communication"]
ItemList = list[str]


def _items(values: list[str] | None, label: str) -> list[str] | None:
    if values is None:
        return None
    cleaned = [value.strip() for value in values if value.strip()]
    if len(cleaned) > 50 or any(len(value) > 1000 for value in cleaned):
        raise HTTPException(422, detail=f"Use at most 50 {label} of up to 1000 characters")
    return cleaned


class Common(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=240)
    user_note: str = Field(default="", max_length=20000)
    project_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)


class DecisionCreate(Common):
    statement: str = Field(min_length=1, max_length=4000)
    reasoning: str = Field(default="", max_length=20000)
    alternatives: ItemList = Field(default_factory=list)
    rejected_alternatives: ItemList = Field(default_factory=list)
    assumptions: ItemList = Field(default_factory=list)
    constraints: ItemList = Field(default_factory=list)
    status: Literal["proposed", "confirmed", "rejected", "unresolved"] | None = None
    origin: Origin = "user"
    decided_at: datetime | None = None
    review_at: datetime | None = None
    expected_outcome: str = Field(default="", max_length=4000)
    actual_outcome: str = Field(default="", max_length=4000)


class DecisionPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=240)
    user_note: str | None = Field(default=None, max_length=20000)
    statement: str | None = Field(default=None, min_length=1, max_length=4000)
    reasoning: str | None = Field(default=None, max_length=20000)
    alternatives: ItemList | None = None
    rejected_alternatives: ItemList | None = None
    assumptions: ItemList | None = None
    constraints: ItemList | None = None
    status: Literal["rejected", "unresolved"] | None = None
    decided_at: datetime | None = None
    review_at: datetime | None = None
    expected_outcome: str | None = Field(default=None, max_length=4000)
    actual_outcome: str | None = Field(default=None, max_length=4000)


class CorrectionCreate(Common):
    original_statement: str = Field(default="", max_length=4000)
    corrected_statement: str = Field(min_length=1, max_length=4000)
    scope: Scope = "global"
    scope_ref: str | None = Field(default=None, min_length=1, max_length=240)
    applicability: str = Field(default="", max_length=2000)
    expires_at: datetime | None = None
    origin: Origin = "user"
    confirmation: Literal["proposed", "confirmed"] | None = None


class CorrectionPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=240)
    user_note: str | None = Field(default=None, max_length=20000)
    original_statement: str | None = Field(default=None, max_length=4000)
    corrected_statement: str | None = Field(default=None, min_length=1, max_length=4000)
    scope: Scope | None = None
    scope_ref: str | None = Field(default=None, min_length=1, max_length=240)
    applicability: str | None = Field(default=None, max_length=2000)
    expires_at: datetime | None = None


class PreferenceCreate(Common):
    statement: str = Field(min_length=1, max_length=4000)
    category: str = Field(min_length=1, max_length=80)
    scope: PreferenceScope = "global"
    scope_ref: str | None = Field(default=None, min_length=1, max_length=240)
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    origin: Origin = "user"
    confirmation: Literal["proposed", "confirmed"] | None = None


class PreferencePatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=240)
    user_note: str | None = Field(default=None, max_length=20000)
    statement: str | None = Field(default=None, min_length=1, max_length=4000)
    category: str | None = Field(default=None, min_length=1, max_length=80)
    scope: PreferenceScope | None = None
    scope_ref: str | None = Field(default=None, min_length=1, max_length=240)
    effective_from: datetime | None = None
    effective_to: datetime | None = None


def _text(value: str | None, label: str, required: bool = True) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if required and not cleaned:
        raise HTTPException(422, detail=f"{label} cannot be empty")
    return cleaned


def check_scope(db, account_id, scope: str, scope_ref: str | None, expires_at=None, temporary_allowed=True) -> str | None:
    if scope == "temporary":
        if not temporary_allowed:
            raise HTTPException(422, detail="Preferences cannot be temporary")
        if expires_at is None:
            raise HTTPException(422, detail="A temporary correction needs an expiry time")
        if expires_at <= datetime.now(timezone.utc):
            raise HTTPException(422, detail="A temporary correction must expire in the future")
    elif expires_at is not None:
        raise HTTPException(422, detail="Only temporary corrections can expire")
    if scope == "global":
        if scope_ref is not None:
            raise HTTPException(422, detail="Global scope has no reference")
        return None
    if scope in ("project", "application", "task") and not scope_ref:
        raise HTTPException(422, detail=f"Name the {scope} this applies to")
    if scope == "project":
        try:
            project_id = uuid.UUID(scope_ref)
        except ValueError as exc:
            raise HTTPException(422, detail="Project scope needs a project ID") from exc
        # FOR SHARE blocks a concurrent project deletion until this scope is saved.
        if not db.execute("SELECT 1 FROM projects WHERE id = %s AND account_id = %s FOR SHARE",
                          (project_id, account_id)).fetchone():
            raise HTTPException(404, detail="Project not found")
        return str(project_id)
    return scope_ref.strip() if scope_ref else None


def _create_memory(db, account_id, memory_type: str, title: str, payload: Common) -> uuid.UUID:
    project_ids = list(dict.fromkeys(payload.project_ids))
    if project_ids:
        owned = db.execute("SELECT id FROM projects WHERE account_id = %s AND id = ANY(%s)",
                           (account_id, project_ids)).fetchall()
        if len(owned) != len(project_ids):
            raise HTTPException(404, detail="Project not found")
    memory_id = uuid.uuid4()
    db.execute("""INSERT INTO memories (id, account_id, kind, title, captured_at, status, user_note, memory_type)
        VALUES (%s, %s, 'note', %s, now(), 'ready', %s, %s)""",
        (memory_id, account_id, title[:240], payload.user_note, memory_type))
    for project_id in project_ids:
        db.execute("INSERT INTO memory_projects (account_id, memory_id, project_id) VALUES (%s, %s, %s)",
                   (account_id, memory_id, project_id))
    return memory_id


def _title(payload_title: str | None, fallback: str) -> str:
    title = (payload_title or "").strip() or fallback.strip().splitlines()[0]
    return title[:240]


def fetch(db, account_id, memory_type: str, memory_id) -> dict | None:
    table = TABLES[memory_type]
    row = db.execute(f"""SELECT {MEMORY_COLUMNS}, to_jsonb(d) - 'account_id' - 'memory_type' AS details,
        ({AUTHORITATIVE[memory_type]}) AS authoritative
        FROM memories m JOIN {table} d ON d.memory_id = m.id AND d.account_id = m.account_id
        WHERE m.id = %s AND m.account_id = %s""", (memory_id, account_id)).fetchone()
    return row


def _owned(db, account_id, memory_type: str, memory_id, lock=True) -> dict:
    table = TABLES[memory_type]
    row = db.execute(f"SELECT * FROM {table} WHERE memory_id = %s AND account_id = %s"
                     + (" FOR UPDATE" if lock else ""), (memory_id, account_id)).fetchone()
    if row is None:
        raise HTTPException(404, detail=f"{memory_type.capitalize()} not found")
    return row


def _update_memory(db, account_id, memory_id, title, user_note) -> None:
    db.execute("""UPDATE memories SET title = COALESCE(%s, title), user_note = COALESCE(%s, user_note),
        updated_at = now() WHERE id = %s AND account_id = %s""", (title, user_note, memory_id, account_id))


def _list(memory_type: str, account_id, where: str, params: tuple, limit: int, offset: int) -> dict:
    table = TABLES[memory_type]
    base = f"""FROM memories m JOIN {table} d ON d.memory_id = m.id AND d.account_id = m.account_id
        WHERE m.account_id = %s {where}"""
    with connection() as db:
        total = db.execute(f"SELECT count(*) AS total {base}", (account_id, *params)).fetchone()["total"]
        rows = db.execute(f"""SELECT {MEMORY_COLUMNS}, to_jsonb(d) - 'account_id' - 'memory_type' AS details,
            ({AUTHORITATIVE[memory_type]}) AS authoritative {base}
            ORDER BY m.captured_at DESC, m.id DESC LIMIT %s OFFSET %s""",
            (account_id, *params, limit, offset)).fetchall()
    return {"data": {"items": rows, "total": total, "limit": limit, "offset": offset}, "error": None}


def _project_filter(project_id):
    if project_id is None:
        return "", ()
    return (" AND EXISTS (SELECT 1 FROM memory_projects mp WHERE mp.memory_id = m.id "
            "AND mp.account_id = m.account_id AND mp.project_id = %s)", (project_id,))


def _delete(memory_type: str, memory_id, session) -> dict:
    with connection() as db:
        _owned(db, session["account_id"], memory_type, memory_id, lock=False)
    return delete_memory(memory_id, session)


# Decisions -----------------------------------------------------------------

@router.post("/decisions", status_code=201)
def create_decision(payload: DecisionCreate, session: dict = Depends(write_session)) -> dict:
    account_id = session["account_id"]
    statement = _text(payload.statement, "Decision")
    if payload.origin == "reviewed_ai":
        if payload.status not in (None, "proposed"):
            raise HTTPException(422, detail="AI-originated decisions start as proposals")
        status = "proposed"
    else:
        status = payload.status or "confirmed"
    lists = {key: _items(getattr(payload, key), key.replace("_", " "))
             for key in ("alternatives", "rejected_alternatives", "assumptions", "constraints")}
    with connection() as db:
        memory_id = _create_memory(db, account_id, "decision", _title(payload.title, statement), payload)
        db.execute("""INSERT INTO memory_decisions (memory_id, account_id, statement, reasoning, alternatives,
            rejected_alternatives, assumptions, constraints, status, origin, decided_at, review_at,
            expected_outcome, actual_outcome, confirmed_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (memory_id, account_id, statement, payload.reasoning, json.dumps(lists["alternatives"]),
             json.dumps(lists["rejected_alternatives"]), json.dumps(lists["assumptions"]),
             json.dumps(lists["constraints"]), status, payload.origin, payload.decided_at, payload.review_at,
             payload.expected_outcome, payload.actual_outcome,
             datetime.now(timezone.utc) if status == "confirmed" else None))
        row = fetch(db, account_id, "decision", memory_id)
    return {"data": row, "error": None}


@router.get("/decisions")
def list_decisions(session: dict = Depends(current_session),
                   status: Literal["all", "proposed", "confirmed", "rejected", "superseded", "unresolved"] = "all",
                   project_id: uuid.UUID | None = None,
                   limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0)) -> dict:
    where, params = _project_filter(project_id)
    if status != "all":
        where += " AND d.status = %s"
        params += (status,)
    return _list("decision", session["account_id"], where, params, limit, offset)


@router.get("/decisions/{memory_id}")
def get_decision(memory_id: uuid.UUID, session: dict = Depends(current_session)) -> dict:
    with connection() as db:
        row = fetch(db, session["account_id"], "decision", memory_id)
    if row is None:
        raise HTTPException(404, detail="Decision not found")
    return {"data": row, "error": None}


@router.patch("/decisions/{memory_id}")
def update_decision(memory_id: uuid.UUID, payload: DecisionPatch, session: dict = Depends(write_session)) -> dict:
    if not payload.model_fields_set:
        raise HTTPException(422, detail="No changes supplied")
    account_id = session["account_id"]
    fields = payload.model_fields_set
    with connection() as db:
        current = _owned(db, account_id, "decision", memory_id)
        if payload.status is not None and current["status"] == "superseded":
            raise HTTPException(409, detail="A superseded decision keeps its status")
        values = {}
        if "statement" in fields and payload.statement is not None:
            values["statement"] = _text(payload.statement, "Decision")
        for key in ("reasoning", "expected_outcome", "actual_outcome", "status"):
            if key in fields and getattr(payload, key) is not None:
                values[key] = getattr(payload, key)
        for key in ("decided_at", "review_at"):
            if key in fields:
                values[key] = getattr(payload, key)
        for key in ("alternatives", "rejected_alternatives", "assumptions", "constraints"):
            if key in fields and getattr(payload, key) is not None:
                values[key] = json.dumps(_items(getattr(payload, key), key.replace("_", " ")))
        if values:
            assignments = ", ".join(f"{key} = %s" for key in values)
            db.execute(f"UPDATE memory_decisions SET {assignments}, updated_at = now() "
                       "WHERE memory_id = %s AND account_id = %s", (*values.values(), memory_id, account_id))
        title = _text(payload.title, "Title") if "title" in fields else None
        _update_memory(db, account_id, memory_id, title, payload.user_note)
        row = fetch(db, account_id, "decision", memory_id)
    return {"data": row, "error": None}


@router.post("/decisions/{memory_id}/confirm")
def confirm_decision(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    account_id = session["account_id"]
    with connection() as db:
        current = _owned(db, account_id, "decision", memory_id)
        if current["status"] == "superseded":
            raise HTTPException(409, detail="A superseded decision cannot be confirmed")
        db.execute("""UPDATE memory_decisions SET status = 'confirmed', confirmed_at = COALESCE(confirmed_at, now()),
            updated_at = now() WHERE memory_id = %s AND account_id = %s""", (memory_id, account_id))
        row = fetch(db, account_id, "decision", memory_id)
    return {"data": row, "error": None}


@router.delete("/decisions/{memory_id}")
def delete_decision(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    return _delete("decision", memory_id, session)


# Corrections ---------------------------------------------------------------

@router.post("/corrections", status_code=201)
def create_correction(payload: CorrectionCreate, session: dict = Depends(write_session)) -> dict:
    account_id = session["account_id"]
    corrected = _text(payload.corrected_statement, "Corrected statement")
    if payload.origin == "reviewed_ai" and payload.confirmation == "confirmed":
        raise HTTPException(422, detail="AI-originated corrections start as proposals")
    confirmation = payload.confirmation or ("confirmed" if payload.origin == "user" else "proposed")
    with connection() as db:
        scope_ref = check_scope(db, account_id, payload.scope, payload.scope_ref, payload.expires_at)
        memory_id = _create_memory(db, account_id, "correction", _title(payload.title, corrected), payload)
        db.execute("""INSERT INTO memory_corrections (memory_id, account_id, original_statement,
            corrected_statement, scope, scope_ref, applicability, expires_at, confirmation, origin, confirmed_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (memory_id, account_id, payload.original_statement.strip(), corrected, payload.scope, scope_ref,
             payload.applicability, payload.expires_at, confirmation, payload.origin,
             datetime.now(timezone.utc) if confirmation == "confirmed" else None))
        row = fetch(db, account_id, "correction", memory_id)
    return {"data": row, "error": None}


@router.get("/corrections")
def list_corrections(session: dict = Depends(current_session), scope: Literal["all"] | Scope = "all",
                     confirmation: Literal["all", "proposed", "confirmed"] = "all",
                     active_only: bool = False, project_id: uuid.UUID | None = None,
                     limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0)) -> dict:
    where, params = _project_filter(project_id)
    if scope != "all":
        where += " AND d.scope = %s"
        params += (scope,)
    if confirmation != "all":
        where += " AND d.confirmation = %s"
        params += (confirmation,)
    if active_only:
        where += f" AND ({AUTHORITATIVE['correction']})"
    return _list("correction", session["account_id"], where, params, limit, offset)


@router.get("/corrections/{memory_id}")
def get_correction(memory_id: uuid.UUID, session: dict = Depends(current_session)) -> dict:
    with connection() as db:
        row = fetch(db, session["account_id"], "correction", memory_id)
    if row is None:
        raise HTTPException(404, detail="Correction not found")
    return {"data": row, "error": None}


@router.patch("/corrections/{memory_id}")
def update_correction(memory_id: uuid.UUID, payload: CorrectionPatch, session: dict = Depends(write_session)) -> dict:
    if not payload.model_fields_set:
        raise HTTPException(422, detail="No changes supplied")
    account_id = session["account_id"]
    fields = payload.model_fields_set
    with connection() as db:
        current = _owned(db, account_id, "correction", memory_id)
        scope = payload.scope or current["scope"]
        if current["scope"] == "temporary" and scope != "temporary":
            # A temporary instruction never silently becomes a lasting rule; save a new correction instead.
            raise HTTPException(422, detail="A temporary correction cannot become permanent")
        scope_ref = payload.scope_ref if "scope_ref" in fields else (
            current["scope_ref"] if scope == current["scope"] else None)
        expires_at = payload.expires_at if "expires_at" in fields else (
            current["expires_at"] if scope == "temporary" else None)
        scope_ref = check_scope(db, account_id, scope, scope_ref, expires_at)
        values = {"scope": scope, "scope_ref": scope_ref, "expires_at": expires_at}
        if "corrected_statement" in fields and payload.corrected_statement is not None:
            values["corrected_statement"] = _text(payload.corrected_statement, "Corrected statement")
        for key in ("original_statement", "applicability"):
            if key in fields and getattr(payload, key) is not None:
                values[key] = getattr(payload, key).strip()
        assignments = ", ".join(f"{key} = %s" for key in values)
        db.execute(f"UPDATE memory_corrections SET {assignments}, updated_at = now() "
                   "WHERE memory_id = %s AND account_id = %s", (*values.values(), memory_id, account_id))
        title = _text(payload.title, "Title") if "title" in fields else None
        _update_memory(db, account_id, memory_id, title, payload.user_note)
        row = fetch(db, account_id, "correction", memory_id)
    return {"data": row, "error": None}


def _set_flag(memory_type: str, memory_id, session, assignment: str) -> dict:
    account_id = session["account_id"]
    with connection() as db:
        _owned(db, account_id, memory_type, memory_id)
        db.execute(f"UPDATE {TABLES[memory_type]} SET {assignment}, updated_at = now() "
                   "WHERE memory_id = %s AND account_id = %s", (memory_id, account_id))
        row = fetch(db, account_id, memory_type, memory_id)
    return {"data": row, "error": None}


CONFIRM = "confirmation = 'confirmed', confirmed_at = COALESCE(confirmed_at, now())"


@router.post("/corrections/{memory_id}/confirm")
def confirm_correction(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    return _set_flag("correction", memory_id, session, CONFIRM)


@router.post("/corrections/{memory_id}/disable")
def disable_correction(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    return _set_flag("correction", memory_id, session, "enabled = false")


@router.post("/corrections/{memory_id}/enable")
def enable_correction(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    return _set_flag("correction", memory_id, session, "enabled = true")


@router.delete("/corrections/{memory_id}")
def delete_correction(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    return _delete("correction", memory_id, session)


# Preferences ---------------------------------------------------------------

def _effective(effective_from, effective_to) -> None:
    if effective_from is not None and effective_to is not None and effective_to < effective_from:
        raise HTTPException(422, detail="effective_to must not be before effective_from")


@router.post("/preferences", status_code=201)
def create_preference(payload: PreferenceCreate, session: dict = Depends(write_session)) -> dict:
    account_id = session["account_id"]
    statement = _text(payload.statement, "Preference")
    category = _text(payload.category, "Category")
    _effective(payload.effective_from, payload.effective_to)
    if payload.origin == "reviewed_ai" and payload.confirmation == "confirmed":
        raise HTTPException(422, detail="AI-originated preferences start as proposals")
    confirmation = payload.confirmation or ("confirmed" if payload.origin == "user" else "proposed")
    with connection() as db:
        scope_ref = check_scope(db, account_id, payload.scope, payload.scope_ref, temporary_allowed=False)
        memory_id = _create_memory(db, account_id, "preference", _title(payload.title, statement), payload)
        db.execute("""INSERT INTO memory_preferences (memory_id, account_id, statement, category, scope,
            scope_ref, effective_from, effective_to, confirmation, origin, confirmed_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (memory_id, account_id, statement, category, payload.scope, scope_ref, payload.effective_from,
             payload.effective_to, confirmation, payload.origin,
             datetime.now(timezone.utc) if confirmation == "confirmed" else None))
        row = fetch(db, account_id, "preference", memory_id)
    return {"data": row, "error": None}


@router.get("/preferences")
def list_preferences(session: dict = Depends(current_session), category: str | None = Query(default=None, max_length=80),
                     confirmation: Literal["all", "proposed", "confirmed"] = "all",
                     active_only: bool = False, project_id: uuid.UUID | None = None,
                     limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0)) -> dict:
    where, params = _project_filter(project_id)
    if category:
        where += " AND lower(d.category) = lower(%s)"
        params += (category,)
    if confirmation != "all":
        where += " AND d.confirmation = %s"
        params += (confirmation,)
    if active_only:
        where += f" AND ({AUTHORITATIVE['preference']})"
    return _list("preference", session["account_id"], where, params, limit, offset)


@router.get("/preferences/{memory_id}")
def get_preference(memory_id: uuid.UUID, session: dict = Depends(current_session)) -> dict:
    with connection() as db:
        row = fetch(db, session["account_id"], "preference", memory_id)
    if row is None:
        raise HTTPException(404, detail="Preference not found")
    return {"data": row, "error": None}


@router.patch("/preferences/{memory_id}")
def update_preference(memory_id: uuid.UUID, payload: PreferencePatch, session: dict = Depends(write_session)) -> dict:
    if not payload.model_fields_set:
        raise HTTPException(422, detail="No changes supplied")
    account_id = session["account_id"]
    fields = payload.model_fields_set
    with connection() as db:
        current = _owned(db, account_id, "preference", memory_id)
        scope = payload.scope or current["scope"]
        scope_ref = payload.scope_ref if "scope_ref" in fields else (
            current["scope_ref"] if scope == current["scope"] else None)
        scope_ref = check_scope(db, account_id, scope, scope_ref, temporary_allowed=False)
        effective_from = payload.effective_from if "effective_from" in fields else current["effective_from"]
        effective_to = payload.effective_to if "effective_to" in fields else current["effective_to"]
        _effective(effective_from, effective_to)
        values = {"scope": scope, "scope_ref": scope_ref, "effective_from": effective_from,
                  "effective_to": effective_to}
        if "statement" in fields and payload.statement is not None:
            values["statement"] = _text(payload.statement, "Preference")
        if "category" in fields and payload.category is not None:
            values["category"] = _text(payload.category, "Category")
        assignments = ", ".join(f"{key} = %s" for key in values)
        db.execute(f"UPDATE memory_preferences SET {assignments}, updated_at = now() "
                   "WHERE memory_id = %s AND account_id = %s", (*values.values(), memory_id, account_id))
        title = _text(payload.title, "Title") if "title" in fields else None
        _update_memory(db, account_id, memory_id, title, payload.user_note)
        row = fetch(db, account_id, "preference", memory_id)
    return {"data": row, "error": None}


@router.post("/preferences/{memory_id}/confirm")
def confirm_preference(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    return _set_flag("preference", memory_id, session, CONFIRM)


@router.post("/preferences/{memory_id}/disable")
def disable_preference(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    return _set_flag("preference", memory_id, session, "enabled = false")


@router.post("/preferences/{memory_id}/enable")
def enable_preference(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    return _set_flag("preference", memory_id, session, "enabled = true")


@router.delete("/preferences/{memory_id}")
def delete_preference(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    return _delete("preference", memory_id, session)
