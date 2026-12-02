"""Account-scoped note/link records for the first PostgreSQL workflow."""

import uuid
import hashlib
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .auth import current_session, write_session
from .database import connection
from .object_cleanup import cleanup_one
from .extract_docx import MIME as DOCX_MIME
from .organization import assignments_for

router = APIRouter(prefix="/v1/memories", tags=["memories"])
FIELDS = ("id, kind, title, source_uri, source_domain, captured_at, published_at, status, user_note, "
          "capture_reason, capture_method, source_author, source_image_uri, created_at, updated_at, "
          "memory_type, open_state, currency, valid_from, valid_to, superseded_by, capture_context")
MemoryType = Literal["content", "decision", "correction", "preference", "question", "assumption", "task", "session"]
# Types with their own detail table are created through their dedicated endpoints.
PLAIN_TYPES = ("content", "question", "assumption", "task", "session")
OPEN_TYPES = ("question", "assumption", "task")
Currency = Literal["current", "superseded", "outdated", "historical"]


class MemoryInput(BaseModel):
    kind: Literal["note", "link", "snippet"]
    title: str = Field(min_length=1, max_length=240)
    source_uri: str | None = Field(default=None, max_length=2048)
    user_note: str = Field(default="", max_length=20000)
    body: str | None = Field(default=None, max_length=2 * 1024 * 1024)
    memory_type: Literal["content", "question", "assumption", "task", "session"] = "content"
    open_state: Literal["open", "resolved"] | None = None
    valid_from: datetime | None = None
    valid_to: datetime | None = None


class MemoryPatch(BaseModel):
    kind: Literal["note", "link", "snippet"] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=240)
    source_uri: str | None = Field(default=None, max_length=2048)
    user_note: str | None = Field(default=None, max_length=20000)
    body: str | None = Field(default=None, max_length=2 * 1024 * 1024)
    open_state: Literal["open", "resolved"] | None = None
    # 'superseded' is only set by the supersede endpoint, which also records the replacement.
    currency: Literal["current", "outdated", "historical"] | None = None
    valid_from: datetime | None = None
    valid_to: datetime | None = None


class SupersedeInput(BaseModel):
    superseded_by: uuid.UUID
    explanation: str = Field(default="Replaces an earlier memory", min_length=1, max_length=2000)


def check_validity(valid_from, valid_to) -> None:
    if valid_from is not None and valid_to is not None and valid_to < valid_from:
        raise HTTPException(422, detail="valid_to must not be before valid_from")


def typed_open_state(memory_type: str, open_state: str | None) -> str | None:
    if memory_type in OPEN_TYPES:
        return open_state or "open"
    if open_state is not None:
        raise HTTPException(422, detail="Only questions, assumptions, and tasks have an open state")
    return None


def source_domain(kind: str, source_uri: str | None) -> str | None:
    if kind in {"note", "snippet"}:
        if source_uri:
            raise HTTPException(422, detail="Notes and pasted text cannot have a source URL")
        return None
    if not source_uri:
        raise HTTPException(422, detail="Links need an HTTP or HTTPS URL")
    parsed = urlsplit(source_uri)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(422, detail="Enter a valid HTTP or HTTPS URL")
    return parsed.hostname.lower()


def clean_title(value: str) -> str:
    title = value.strip()
    if not title:
        raise HTTPException(422, detail="Title cannot be empty")
    return title


def clean_body(kind: str, body: str | None) -> str | None:
    if kind != "snippet":
        if body is not None:
            raise HTTPException(422, detail="Only snippets can have pasted text")
        return None
    if body is None or not body.strip():
        raise HTTPException(422, detail="Paste some text to save a snippet")
    if len(body.encode("utf-8")) > 2 * 1024 * 1024:
        raise HTTPException(413, detail="Pasted text exceeds 2 MiB")
    return body


def insert_snippet_content(db, account_id, memory_id, body: str, version: int) -> None:
    db.execute("""INSERT INTO memory_contents (id, account_id, memory_id, version, provenance,
        body, content_sha256, processor_version, status, is_active)
        VALUES (%s, %s, %s, %s, 'user', %s, %s, NULL, 'ready', true)""",
        (uuid.uuid4(), account_id, memory_id, version, body, hashlib.sha256(body.encode("utf-8")).hexdigest()))


@router.post("", status_code=201)
def create_memory(payload: MemoryInput, session: dict = Depends(write_session)) -> dict:
    title = clean_title(payload.title)
    domain = source_domain(payload.kind, payload.source_uri)
    body = clean_body(payload.kind, payload.body)
    if payload.memory_type != "content" and payload.kind != "note":
        raise HTTPException(422, detail="Questions, assumptions, tasks, and sessions are saved as notes")
    open_state = typed_open_state(payload.memory_type, payload.open_state)
    check_validity(payload.valid_from, payload.valid_to)
    memory_id = uuid.uuid4()
    with connection() as db:
        row = db.execute(
            "INSERT INTO memories (id, account_id, kind, title, source_uri, source_domain, captured_at, status, "
            "user_note, memory_type, open_state, valid_from, valid_to) "
            f"VALUES (%s, %s, %s, %s, %s, %s, %s, 'ready', %s, %s, %s, %s, %s) RETURNING {FIELDS}",
            (memory_id, session["account_id"], payload.kind, title, payload.source_uri,
             domain, datetime.now(timezone.utc), payload.user_note, payload.memory_type, open_state,
             payload.valid_from, payload.valid_to),
        ).fetchone()
        if body is not None:
            insert_snippet_content(db, session["account_id"], memory_id, body, 1)
    return {"data": row, "error": None}


@router.get("")
def list_memories(
    session: dict = Depends(current_session),
    kind: Literal["all", "note", "link", "document", "web_page", "snippet", "image", "pdf"] = "all",
    q: str = Query(default="", max_length=200),
    sort: Literal["recent", "updated", "title"] = "recent",
    memory_type: Literal["all"] | MemoryType = "all",
    currency: Literal["all"] | Currency = "all",
    # 'attention' = still processing or failed, for the Inbox.
    status: Literal["all", "attention"] = "all",
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    # Escape LIKE metacharacters so the user's words are searched literally.
    search = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    predicate = (
        "account_id = %s AND (%s = 'all' OR kind = %s) "
        "AND (%s = '' OR title ILIKE %s ESCAPE '\\' OR user_note ILIKE %s ESCAPE '\\' "
        "OR source_uri ILIKE %s ESCAPE '\\' OR EXISTS (SELECT 1 FROM memory_contents c "
        "WHERE c.memory_id = memories.id AND c.account_id = memories.account_id "
        "AND c.provenance IN ('user', 'extracted', 'source') AND c.is_active "
        "AND c.body ILIKE %s ESCAPE '\\')) "
        "AND (%s = 'all' OR memory_type = %s) AND (%s = 'all' OR currency = %s) "
        "AND (%s = 'all' OR status IN ('pending', 'processing', 'failed'))"
    )
    params = (session["account_id"], kind, kind, q.strip(), search, search, search, search,
              memory_type, memory_type, currency, currency, status)
    ordering = {
        "recent": "captured_at DESC, id DESC",
        "updated": "updated_at DESC, id DESC",
        "title": "lower(title) ASC, id ASC",
    }[sort]
    with connection() as db:
        total = db.execute(
            f"SELECT count(*) AS total FROM memories WHERE {predicate}", params,
        ).fetchone()["total"]
        rows = db.execute(
            f"SELECT {FIELDS} FROM memories WHERE {predicate} "
            f"ORDER BY {ordering} LIMIT %s OFFSET %s",
            (*params, limit, offset),
        ).fetchall()
    return {"data": {"items": rows, "total": total, "limit": limit, "offset": offset}, "error": None}


@router.get("/{memory_id}")
def get_memory(memory_id: uuid.UUID, session: dict = Depends(current_session)) -> dict:
    with connection() as db:
        row = db.execute(
            f"SELECT {FIELDS} FROM memories WHERE id = %s AND account_id = %s",
            (memory_id, session["account_id"]),
        ).fetchone()
        if row is not None:
            original = db.execute("""SELECT source_filename, mime_type, byte_size FROM memory_assets
                WHERE memory_id = %s AND account_id = %s AND role = 'original' AND storage_state = 'stored'
                LIMIT 1""", (memory_id, session["account_id"])).fetchone()
            row["original_asset"] = original
            row["has_screenshot"] = bool(db.execute(
                "SELECT 1 FROM memory_assets WHERE memory_id = %s AND account_id = %s AND role = 'screenshot' LIMIT 1",
                (memory_id, session["account_id"]),
            ).fetchone())
            project = db.execute("""SELECT p.name FROM memory_projects mp JOIN projects p ON p.id = mp.project_id
                WHERE mp.memory_id = %s AND mp.account_id = %s LIMIT 1""",
                (memory_id, session["account_id"]),
            ).fetchone()
            row["project_name"] = project["name"] if project else None
            row["organization"] = assignments_for(db, session["account_id"], memory_id)
            row["details"] = typed_details(db, session["account_id"], memory_id, row["memory_type"])
    if row is None:
        raise HTTPException(404, detail="Memory not found")
    return {"data": row, "error": None}


DETAIL_TABLES = {"decision": "memory_decisions", "correction": "memory_corrections",
                 "preference": "memory_preferences"}


def typed_details(db, account_id, memory_id, memory_type: str) -> dict | None:
    table = DETAIL_TABLES.get(memory_type)
    if table is None:
        return None
    row = db.execute(f"SELECT * FROM {table} WHERE memory_id = %s AND account_id = %s",
                     (memory_id, account_id)).fetchone()
    if row:
        row.pop("account_id", None)
    return row


@router.post("/{memory_id}/supersede")
def supersede_memory(memory_id: uuid.UUID, payload: SupersedeInput, session: dict = Depends(write_session)) -> dict:
    """Mark a memory as replaced by a newer one, keeping the older memory readable as history."""
    newer_id = payload.superseded_by
    if newer_id == memory_id:
        raise HTTPException(422, detail="A memory cannot supersede itself")
    explanation = payload.explanation.strip()
    if not explanation:
        raise HTTPException(422, detail="Explain why this memory is replaced")
    account_id = session["account_id"]
    with connection() as db:
        # Lock both rows in a stable order so concurrent supersessions cannot interleave.
        rows = db.execute("""SELECT id, currency, memory_type, superseded_by FROM memories
            WHERE account_id = %s AND id = ANY(%s) ORDER BY id FOR UPDATE""",
            (account_id, [memory_id, newer_id])).fetchall()
        if len(rows) != 2:
            raise HTTPException(404, detail="Memory not found")
        older = next(row for row in rows if row["id"] == memory_id)
        if older["currency"] == "superseded":
            raise HTTPException(409, detail="This memory is already superseded")
        # Reject cycles: walking the replacement chain from the newer memory must not reach the older one.
        cursor, seen = newer_id, set()
        while cursor is not None and cursor not in seen:
            if cursor == memory_id:
                raise HTTPException(409, detail="That would create a supersession cycle")
            seen.add(cursor)
            step = db.execute("SELECT superseded_by FROM memories WHERE id = %s AND account_id = %s",
                              (cursor, account_id)).fetchone()
            cursor = step["superseded_by"] if step else None
        db.execute("""UPDATE memories SET currency = 'superseded', superseded_by = %s,
            valid_to = GREATEST(now(), COALESCE(valid_from, now())), updated_at = now()
            WHERE id = %s AND account_id = %s""", (newer_id, memory_id, account_id))
        db.execute("""UPDATE memories SET valid_from = COALESCE(valid_from, now()), updated_at = now()
            WHERE id = %s AND account_id = %s""", (newer_id, account_id))
        if older["memory_type"] == "decision":
            db.execute("""UPDATE memory_decisions SET status = 'superseded', updated_at = now()
                WHERE memory_id = %s AND account_id = %s""", (memory_id, account_id))
        db.execute("""INSERT INTO memory_relationships (id, account_id, from_memory_id, to_memory_id,
            relation_type, explanation, provenance, valid_from)
            VALUES (%s, %s, %s, %s, 'supersedes', %s, 'manual', now())""",
            (uuid.uuid4(), account_id, newer_id, memory_id, explanation))
        row = db.execute(f"SELECT {FIELDS} FROM memories WHERE id = %s AND account_id = %s",
                         (memory_id, account_id)).fetchone()
    return {"data": row, "error": None}


@router.get("/{memory_id}/content")
def get_extracted_content(memory_id: uuid.UUID, session: dict = Depends(current_session)) -> dict:
    with connection() as db:
        row = db.execute(
            "SELECT c.body, c.version, c.provenance, c.content_sha256, c.processor_version "
            "FROM memory_contents c JOIN memories m ON m.id = c.memory_id AND m.account_id = c.account_id "
            "WHERE c.memory_id = %s AND c.account_id = %s AND c.provenance IN ('extracted', 'source', 'user') AND c.is_active "
            "ORDER BY c.version DESC LIMIT 1",
            (memory_id, session["account_id"]),
        ).fetchone()
    if row is None:
        raise HTTPException(404, detail="Extracted content not found")
    return {"data": row, "error": None}


@router.get("/{memory_id}/passages")
def get_passages(memory_id: uuid.UUID, session: dict = Depends(current_session)) -> dict:
    with connection() as db:
        owned = db.execute("SELECT kind FROM memories WHERE id = %s AND account_id = %s",
                           (memory_id, session["account_id"])).fetchone()
        if owned is None:
            raise HTTPException(404, detail="Memory not found")
        rows = db.execute("""SELECT p.ordinal, p.page_number, p.body, p.start_offset, p.end_offset
            FROM content_passages p JOIN memory_contents c
            ON c.id = p.content_id AND c.memory_id = p.memory_id AND c.account_id = p.account_id
            WHERE p.memory_id = %s AND p.account_id = %s AND c.provenance = 'extracted'
            AND c.is_active ORDER BY p.ordinal""", (memory_id, session["account_id"])).fetchall()
    return {"data": {"items": rows}, "error": None}


@router.post("/{memory_id}/reprocess", status_code=202)
def reprocess_memory(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    """Queue a fresh extraction from the immutable owned original."""
    account_id = session["account_id"]
    with connection() as db:
        memory = db.execute("""SELECT kind, capture_method FROM memories WHERE id = %s AND account_id = %s
            FOR UPDATE""", (memory_id, account_id)).fetchone()
        if memory is None:
            raise HTTPException(404, detail="Memory not found")
        if memory["kind"] not in {"document", "pdf", "image", "web_page"} or (memory["kind"] == "web_page" and memory["capture_method"] != "manual"):
            raise HTTPException(422, detail="This memory has no reprocessable source")
        asset = db.execute("""SELECT mime_type FROM memory_assets WHERE memory_id = %s
            AND account_id = %s AND role = 'original' AND storage_state = 'stored' LIMIT 1""",
            (memory_id, account_id)).fetchone() if memory["kind"] != "web_page" else None
        if asset is None and memory["kind"] != "web_page":
            raise HTTPException(409, detail="Original file is unavailable")
        mime = asset["mime_type"] if asset else None
        job_type = ("fetch_url" if memory["kind"] == "web_page" else
                    "extract_image" if memory["kind"] == "image" and mime in {"image/png", "image/jpeg", "image/webp"} else
                    "extract_pdf" if memory["kind"] == "pdf" and mime == "application/pdf" else
                    "extract_docx" if memory["kind"] == "document" and mime == DOCX_MIME else
                    "extract_text" if memory["kind"] == "document" and mime in {"text/plain", "text/markdown"} else None)
        if job_type is None:
            raise HTTPException(422, detail="Unsupported source format")
        active = db.execute("""SELECT id FROM extraction_jobs WHERE memory_id = %s
            AND account_id = %s AND status IN ('pending', 'processing') LIMIT 1""",
            (memory_id, account_id)).fetchone()
        if active:
            return {"data": {"job_id": active["id"], "status": "pending"}, "error": None}
        job_id = uuid.uuid4()
        db.execute("""INSERT INTO extraction_jobs (id, account_id, memory_id, job_type)
            VALUES (%s, %s, %s, %s)""", (job_id, account_id, memory_id, job_type))
        db.execute("""UPDATE memories SET status = 'pending', capture_reason = NULL,
            updated_at = now() WHERE id = %s AND account_id = %s""", (memory_id, account_id))
    return {"data": {"job_id": job_id, "status": "pending"}, "error": None}


@router.patch("/{memory_id}")
def update_memory(memory_id: uuid.UUID, payload: MemoryPatch, session: dict = Depends(write_session)) -> dict:
    if not payload.model_fields_set:
        raise HTTPException(422, detail="No changes supplied")
    with connection() as db:
        existing = db.execute(
            "SELECT kind, source_uri, memory_type, open_state, currency, valid_from, valid_to "
            "FROM memories WHERE id = %s AND account_id = %s",
            (memory_id, session["account_id"]),
        ).fetchone()
        if existing is None:
            raise HTTPException(404, detail="Memory not found")
        if existing["memory_type"] != "content" and payload.kind not in (None, "note"):
            raise HTTPException(422, detail="Typed memories stay notes")
        open_state = existing["open_state"]
        if "open_state" in payload.model_fields_set:
            if existing["memory_type"] not in OPEN_TYPES or payload.open_state is None:
                raise HTTPException(422, detail="Only questions, assumptions, and tasks have an open state")
            open_state = payload.open_state
        currency = existing["currency"]
        if payload.currency is not None:
            if existing["currency"] == "superseded":
                raise HTTPException(409, detail="A superseded memory keeps its history")
            currency = payload.currency
        valid_from = payload.valid_from if "valid_from" in payload.model_fields_set else existing["valid_from"]
        valid_to = payload.valid_to if "valid_to" in payload.model_fields_set else existing["valid_to"]
        check_validity(valid_from, valid_to)
        title = clean_title(payload.title) if "title" in payload.model_fields_set and payload.title is not None else None
        if "title" in payload.model_fields_set and payload.title is None:
            raise HTTPException(422, detail="Title cannot be empty")
        kind = payload.kind if payload.kind is not None else existing["kind"]
        if kind == "snippet":
            if payload.kind is not None and existing["kind"] != "snippet":
                raise HTTPException(422, detail="Convert a note to a snippet by creating a new memory")
            if "body" in payload.model_fields_set:
                body = clean_body(kind, payload.body)
            else:
                body = None
        else:
            body = clean_body(kind, payload.body)
            if existing["kind"] == "snippet":
                raise HTTPException(422, detail="Snippets cannot change type")
        uri = payload.source_uri if "source_uri" in payload.model_fields_set else existing["source_uri"]
        domain = source_domain(kind, uri)
        row = db.execute(
            f"UPDATE memories SET kind = %s, title = COALESCE(%s, title), source_uri = %s, source_domain = %s, "
            f"user_note = COALESCE(%s, user_note), open_state = %s, currency = %s, valid_from = %s, "
            f"valid_to = %s, updated_at = now() "
            f"WHERE id = %s AND account_id = %s RETURNING {FIELDS}",
            (kind, title, uri, domain, payload.user_note, open_state, currency, valid_from, valid_to,
             memory_id, session["account_id"]),
        ).fetchone()
        if body is not None:
            latest = db.execute("""SELECT version FROM memory_contents WHERE memory_id = %s
                AND account_id = %s AND provenance = 'user' AND is_active FOR UPDATE""",
                (memory_id, session["account_id"])).fetchone()
            db.execute("""UPDATE memory_contents SET is_active = false WHERE memory_id = %s
                AND account_id = %s AND provenance = 'user' AND is_active""",
                (memory_id, session["account_id"]))
            insert_snippet_content(db, session["account_id"], memory_id, body, (latest["version"] + 1) if latest else 1)
    return {"data": row, "error": None}


@router.delete("/{memory_id}")
def delete_memory(memory_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    with connection() as db:
        keys = [row["object_key"] for row in db.execute(
            "SELECT object_key FROM memory_assets WHERE memory_id = %s AND account_id = %s",
            (memory_id, session["account_id"]),
        ).fetchall()]
        for key in keys:
            db.execute("INSERT INTO object_deletions (id, account_id, object_key) VALUES (%s, %s, %s)",
                       (uuid.uuid4(), session["account_id"], key))
        deleted = db.execute(
            "DELETE FROM memories WHERE id = %s AND account_id = %s",
            (memory_id, session["account_id"]),
        ).rowcount
    if not deleted:
        raise HTTPException(404, detail="Memory not found")
    for key in keys:
        cleanup_one(account_id=session["account_id"], object_key=key)
    return {"data": {"deleted": True}, "error": None}
