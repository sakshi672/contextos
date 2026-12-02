"""Read-only token routes used by the MCP server (and other integrations).

Every route checks the token's scope and project restriction and writes the access log.
Responses contain the user's saved text, which clients must treat as untrusted data.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from .api_tokens import TokenContext, token_session, visible_memory_clause
from .database import connection
from .typed_memories import AUTHORITATIVE, TABLES

router = APIRouter(prefix="/v1/token", tags=["integrations"])
BASE_COLUMNS = "m.id, m.title, m.currency, m.memory_type, m.captured_at, m.updated_at, m.superseded_by"


def _project_filter(context: TokenContext, project_id) -> tuple[str, tuple]:
    clause, params = visible_memory_clause(context)
    if project_id is not None:
        if context.project_ids is not None and project_id not in context.project_ids:
            raise HTTPException(403, detail="This token cannot read that project")
        clause += (" AND EXISTS (SELECT 1 FROM memory_projects pp WHERE pp.memory_id = m.id "
                   "AND pp.account_id = m.account_id AND pp.project_id = %s)")
        params += (project_id,)
    return clause, params


def _scoped_filter(context: TokenContext, project_id) -> tuple[str, tuple]:
    """Corrections and preferences belong to a project by assignment or by their project scope."""
    clause, params = "", ()
    in_project = ("(EXISTS (SELECT 1 FROM memory_projects mp WHERE mp.memory_id = m.id AND mp.account_id = m.account_id "
                  "AND mp.project_id = ANY(%s::uuid[])) OR (d.scope = 'project' AND d.scope_ref = ANY(%s::text[])))")
    if context.project_ids is not None:
        allowed = [str(value) for value in context.project_ids]
        clause += f" AND {in_project}"
        params += (allowed, allowed)
    if project_id is not None:
        if context.project_ids is not None and project_id not in context.project_ids:
            raise HTTPException(403, detail="This token cannot read that project")
        clause += f" AND {in_project}"
        params += ([str(project_id)], [str(project_id)])
    return clause, params


def _typed(context: TokenContext, memory_type: str, project_id, extra: str, limit: int) -> list[dict]:
    clause, params = (_scoped_filter if memory_type in ("correction", "preference") else _project_filter)(context, project_id)
    with connection() as db:
        rows = db.execute(f"""SELECT {BASE_COLUMNS}, to_jsonb(d) - 'account_id' - 'memory_type' AS details,
                ({AUTHORITATIVE[memory_type]}) AS authoritative
            FROM memories m JOIN {TABLES[memory_type]} d ON d.memory_id = m.id AND d.account_id = m.account_id
            WHERE m.account_id = %s{clause}{extra} ORDER BY m.updated_at DESC, m.id LIMIT %s""",
            (context.account_id, *params, limit)).fetchall()
    context.record(row["id"] for row in rows)
    return rows


@router.get("/projects")
def token_projects(context: TokenContext = Depends(token_session("read"))) -> dict:
    with connection() as db:
        rows = db.execute("""SELECT p.id, p.name, (SELECT count(*) FROM memory_projects mp WHERE mp.project_id = p.id) AS memory_count
            FROM projects p WHERE p.account_id = %s AND (%s::uuid[] IS NULL OR p.id = ANY(%s::uuid[])) ORDER BY lower(p.name)""",
            (context.account_id, context.project_ids, context.project_ids)).fetchall()
    return {"data": {"items": rows}, "error": None}


@router.get("/projects/{project_id}/context")
def token_project_context(project_id: uuid.UUID, context: TokenContext = Depends(token_session("read"))) -> dict:
    """A structured project overview: confirmed decisions, open questions, latest session, recent memories."""
    clause, params = _project_filter(context, project_id)
    with connection() as db:
        project = db.execute("SELECT id, name FROM projects WHERE id = %s AND account_id = %s", (project_id, context.account_id)).fetchone()
        if project is None:
            raise HTTPException(404, detail="Project not found")
        decisions = db.execute(f"""SELECT m.id, m.title, d.statement, d.reasoning FROM memories m
            JOIN memory_decisions d ON d.memory_id = m.id AND d.account_id = m.account_id
            WHERE m.account_id = %s{clause} AND d.status = 'confirmed' AND m.currency = 'current'
            ORDER BY m.updated_at DESC, m.id LIMIT 30""", (context.account_id, *params)).fetchall()
        open_items = db.execute(f"""SELECT m.id, m.title, m.memory_type FROM memories m WHERE m.account_id = %s{clause}
            AND m.open_state = 'open' ORDER BY m.created_at DESC, m.id LIMIT 30""", (context.account_id, *params)).fetchall()
        session = db.execute("""SELECT s.memory_id AS id, s.objective, s.started_at, s.ended_at, s.next_steps, s.open_questions
            FROM memory_sessions s WHERE s.account_id = %s AND s.project_id = %s ORDER BY s.started_at DESC, s.memory_id DESC LIMIT 1""",
            (context.account_id, project_id)).fetchone()
        recent = db.execute(f"""SELECT {BASE_COLUMNS} FROM memories m WHERE m.account_id = %s{clause}
            ORDER BY m.captured_at DESC, m.id LIMIT 15""", (context.account_id, *params)).fetchall()
    context.record([*(row["id"] for row in decisions), *(row["id"] for row in open_items), *(row["id"] for row in recent),
                    *([session["id"]] if session else [])])
    return {"data": {"project": project, "confirmed_decisions": decisions, "open_items": open_items,
                     "latest_session": session, "recent_memories": recent}, "error": None}


@router.get("/decisions")
def token_decisions(context: TokenContext = Depends(token_session("read")), project_id: uuid.UUID | None = None,
                    current_only: bool = False,
                    status: Literal["all", "proposed", "confirmed", "rejected", "superseded", "unresolved"] = "all",
                    limit: int = Query(default=30, ge=1, le=100)) -> dict:
    extra = ""
    if current_only:
        extra = " AND d.status = 'confirmed' AND m.currency = 'current'"
    elif status != "all":
        extra = f" AND d.status = '{status}'"
    return {"data": {"items": _typed(context, "decision", project_id, extra, limit)}, "error": None}


@router.get("/corrections")
def token_corrections(context: TokenContext = Depends(token_session("read")), project_id: uuid.UUID | None = None,
                      active_only: bool = True, limit: int = Query(default=50, ge=1, le=100)) -> dict:
    extra = f" AND ({AUTHORITATIVE['correction']})" if active_only else ""
    return {"data": {"items": _typed(context, "correction", project_id, extra, limit)}, "error": None}


@router.get("/preferences")
def token_preferences(context: TokenContext = Depends(token_session("read")), project_id: uuid.UUID | None = None,
                      active_only: bool = True, limit: int = Query(default=50, ge=1, le=100)) -> dict:
    extra = f" AND ({AUTHORITATIVE['preference']})" if active_only else ""
    return {"data": {"items": _typed(context, "preference", project_id, extra, limit)}, "error": None}


@router.get("/sessions")
def token_sessions(context: TokenContext = Depends(token_session("read")), project_id: uuid.UUID | None = None,
                   limit: int = Query(default=5, ge=1, le=20)) -> dict:
    if project_id is not None and context.project_ids is not None and project_id not in context.project_ids:
        raise HTTPException(403, detail="This token cannot read that project")
    with connection() as db:
        rows = db.execute("""SELECT s.memory_id AS id, s.project_id, p.name AS project_name, s.objective, s.purpose, s.started_at,
                s.ended_at, s.completed, s.open_questions, s.unresolved_problems, s.next_steps
            FROM memory_sessions s LEFT JOIN projects p ON p.id = s.project_id
            WHERE s.account_id = %s AND (%s::uuid IS NULL OR s.project_id = %s::uuid)
              AND (%s::uuid[] IS NULL OR s.project_id = ANY(%s::uuid[]))
            ORDER BY s.started_at DESC, s.memory_id DESC LIMIT %s""",
            (context.account_id, project_id, project_id, context.project_ids, context.project_ids, limit)).fetchall()
    context.record(row["id"] for row in rows)
    return {"data": {"items": rows}, "error": None}
