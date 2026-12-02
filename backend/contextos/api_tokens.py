"""Unified scoped bearer tokens with a content-free access log.

Web sessions create, list, and revoke tokens; the secret is shown once. Clients
(desktop, MCP, API) authenticate with `Authorization: Bearer ctx_...`. The
existing extension pairing flow keeps its own credentials for now.
"""

import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .auth import current_session, token_hash, write_session
from .database import connection
from .memories import FIELDS

router = APIRouter(prefix="/v1", tags=["tokens"])
Scope = Literal["capture", "read", "compile", "write_proposals"]
ClientKind = Literal["extension", "desktop", "mcp", "api"]
TOKEN_PREFIX = "ctx_"
TOKEN_FIELDS = "id, name, client_kind, scopes, project_ids, created_at, expires_at, revoked_at, last_used_at"
MEMORY_COLUMNS = ", ".join("m." + name.strip() for name in FIELDS.split(","))


class TokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    client_kind: ClientKind
    scopes: list[Scope] = Field(min_length=1, max_length=4)
    project_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=100)
    expires_in_days: int = Field(default=90, ge=1, le=365)


@dataclass
class TokenContext:
    token_id: uuid.UUID
    account_id: uuid.UUID
    scopes: list[str]
    project_ids: list[uuid.UUID] | None
    log_id: uuid.UUID
    memory_ids: list[uuid.UUID] = field(default_factory=list)

    def allows_project(self, project_id) -> bool:
        return self.project_ids is None or project_id in self.project_ids

    def record(self, memory_ids) -> None:
        """Attach the memory IDs this request returned to its access-log entry."""
        ids = [uuid.UUID(str(value)) for value in memory_ids]
        if not ids:
            return
        self.memory_ids.extend(ids)
        with connection() as db:
            db.execute("UPDATE token_access_log SET memory_ids = %s WHERE id = %s AND account_id = %s",
                       (self.memory_ids, self.log_id, self.account_id))


def token_session(required_scope: Scope | None):
    """Dependency factory: verify a scoped bearer token, log the access, and return its context."""

    def dependency(request: Request, authorization: str | None = Header(default=None)) -> TokenContext:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token.startswith(TOKEN_PREFIX):
            raise HTTPException(401, detail="A Context OS access token is required")
        with connection() as db:
            row = db.execute("""SELECT id, account_id, scopes, project_ids FROM api_tokens
                WHERE token_hash = %s AND revoked_at IS NULL AND expires_at > now()""",
                (token_hash(token),)).fetchone()
            if row is None:
                raise HTTPException(401, detail="Access token is invalid, expired, or revoked")
            route = getattr(request.scope.get("route"), "path", request.url.path)[:300]
            denied = required_scope is not None and required_scope not in row["scopes"]
            requested_project = request.query_params.get("project_id") or request.path_params.get("project_id")
            if not denied and requested_project and row["project_ids"] is not None:
                try:
                    denied = uuid.UUID(requested_project) not in row["project_ids"]
                except ValueError:
                    denied = True
            log_id = uuid.uuid4()
            db.execute("""INSERT INTO token_access_log (id, account_id, token_id, method, route, status_code)
                VALUES (%s, %s, %s, %s, %s, %s)""",
                (log_id, row["account_id"], row["id"], request.method[:10], route, 403 if denied else None))
            db.execute("UPDATE api_tokens SET last_used_at = now() WHERE id = %s", (row["id"],))
        if denied:
            raise HTTPException(403, detail="This token does not allow that request")
        return TokenContext(row["id"], row["account_id"], list(row["scopes"]),
                            list(row["project_ids"]) if row["project_ids"] is not None else None, log_id)

    return dependency


def visible_memory_clause(context: TokenContext) -> tuple[str, tuple]:
    """SQL predicate on alias m limiting a project-restricted token to its projects' memories."""
    if context.project_ids is None:
        return "", ()
    return (" AND EXISTS (SELECT 1 FROM memory_projects mp WHERE mp.memory_id = m.id "
            "AND mp.account_id = m.account_id AND mp.project_id = ANY(%s))", (context.project_ids,))


# Web-session token management ---------------------------------------------------

@router.post("/tokens", status_code=201)
def create_token(payload: TokenCreate, session: dict = Depends(write_session)) -> dict:
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, detail="Name this token")
    account_id = session["account_id"]
    project_ids = list(dict.fromkeys(payload.project_ids)) if payload.project_ids is not None else None
    secret = TOKEN_PREFIX + secrets.token_urlsafe(32)
    with connection() as db:
        if project_ids:
            owned = db.execute("SELECT id FROM projects WHERE account_id = %s AND id = ANY(%s)",
                               (account_id, project_ids)).fetchall()
            if len(owned) != len(project_ids):
                raise HTTPException(404, detail="Project not found")
        row = db.execute(f"""INSERT INTO api_tokens (id, account_id, name, client_kind, token_hash, scopes,
            project_ids, expires_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING {TOKEN_FIELDS}""",
            (uuid.uuid4(), account_id, name, payload.client_kind, token_hash(secret),
             sorted(set(payload.scopes)), project_ids,
             datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days))).fetchone()
    # The secret is returned only here; the server keeps only its hash.
    return {"data": row | {"token": secret}, "error": None}


@router.get("/tokens")
def list_tokens(session: dict = Depends(current_session)) -> dict:
    with connection() as db:
        rows = db.execute(f"""SELECT {TOKEN_FIELDS}, (revoked_at IS NULL AND expires_at > now()) AS active
            FROM api_tokens WHERE account_id = %s ORDER BY created_at DESC, id""",
            (session["account_id"],)).fetchall()
    return {"data": {"items": rows}, "error": None}


@router.post("/tokens/{token_id}/revoke")
def revoke_token(token_id: uuid.UUID, session: dict = Depends(write_session)) -> dict:
    with connection() as db:
        row = db.execute(f"""UPDATE api_tokens SET revoked_at = COALESCE(revoked_at, now())
            WHERE id = %s AND account_id = %s RETURNING {TOKEN_FIELDS}""",
            (token_id, session["account_id"])).fetchone()
    if row is None:
        raise HTTPException(404, detail="Token not found")
    return {"data": row, "error": None}


@router.get("/tokens/{token_id}/access-log")
def token_access_log(token_id: uuid.UUID, session: dict = Depends(current_session),
                     limit: int = Query(default=100, ge=1, le=500),
                     offset: int = Query(default=0, ge=0)) -> dict:
    account_id = session["account_id"]
    with connection() as db:
        if not db.execute("SELECT 1 FROM api_tokens WHERE id = %s AND account_id = %s",
                          (token_id, account_id)).fetchone():
            raise HTTPException(404, detail="Token not found")
        rows = db.execute("""SELECT id, at, method, route, status_code, memory_ids FROM token_access_log
            WHERE token_id = %s AND account_id = %s ORDER BY at DESC, id DESC LIMIT %s OFFSET %s""",
            (token_id, account_id, limit, offset)).fetchall()
        # Titles only (never content) so the owner can recognise what a client read.
        ids = list({memory_id for row in rows for memory_id in row["memory_ids"]})
        titles = {row["id"]: row["title"] for row in db.execute(
            "SELECT id, title FROM memories WHERE account_id = %s AND id = ANY(%s)", (account_id, ids))} if ids else {}
        for row in rows:
            row["memories"] = [{"id": memory_id, "title": titles.get(memory_id)} for memory_id in row["memory_ids"]]
    return {"data": {"items": rows}, "error": None}


# Token-authenticated read surface (first consumer; MCP and desktop build on this) --

@router.get("/token/session")
def token_info(context: TokenContext = Depends(token_session(None))) -> dict:
    return {"data": {"token_id": context.token_id, "scopes": context.scopes,
                     "project_ids": context.project_ids}, "error": None}


@router.post("/token/revoke")
def token_revoke_self(context: TokenContext = Depends(token_session(None))) -> dict:
    """Let a client (for example the desktop app on unpair) revoke its own token."""
    with connection() as db:
        db.execute("UPDATE api_tokens SET revoked_at = COALESCE(revoked_at, now()) WHERE id = %s AND account_id = %s",
                   (context.token_id, context.account_id))
    return {"data": {"revoked": True}, "error": None}


@router.get("/token/memories")
def token_memories(context: TokenContext = Depends(token_session("read")),
                   project_id: uuid.UUID | None = None,
                   limit: int = Query(default=20, ge=1, le=100)) -> dict:
    clause, params = visible_memory_clause(context)
    if project_id is not None:
        clause += (" AND EXISTS (SELECT 1 FROM memory_projects pp WHERE pp.memory_id = m.id "
                   "AND pp.account_id = m.account_id AND pp.project_id = %s)")
        params += (project_id,)
    with connection() as db:
        rows = db.execute(f"""SELECT {MEMORY_COLUMNS} FROM memories m WHERE m.account_id = %s {clause}
            ORDER BY m.captured_at DESC, m.id DESC LIMIT %s""",
            (context.account_id, *params, limit)).fetchall()
    context.record(row["id"] for row in rows)
    return {"data": {"items": rows}, "error": None}


@router.get("/token/memories/{memory_id}")
def token_memory(memory_id: uuid.UUID, context: TokenContext = Depends(token_session("read"))) -> dict:
    clause, params = visible_memory_clause(context)
    with connection() as db:
        row = db.execute(f"SELECT {MEMORY_COLUMNS} FROM memories m WHERE m.id = %s AND m.account_id = %s {clause}",
                         (memory_id, context.account_id, *params)).fetchone()
    if row is None:
        raise HTTPException(404, detail="Memory not found")
    context.record([row["id"]])
    return {"data": row, "error": None}
