"""Versioned FastAPI entry point for the PostgreSQL-backed web app."""

from fastapi import FastAPI, HTTPException, Request
import psycopg

from .database import connection
from .auth import router as auth_router
from .memories import router as memories_router
from .uploads import router as uploads_router
from .exports import router as exports_router
from .imports import router as imports_router
from .recovery import router as recovery_router
from .extension_auth import router as extension_router
from .captures import router as captures_router
from .manual_urls import router as manual_urls_router
from .search import router as search_router
from .organization import router as organization_router
from .exploration import router as exploration_router
from .ai_settings import router as ai_settings_router
from .ai_search import router as ai_search_router
from .ai_assistant import router as ai_assistant_router
from .ai_suggestions import router as ai_suggestions_router
from .ai_analysis import router as ai_analysis_router
from .typed_memories import router as typed_memories_router
from .api_tokens import router as api_tokens_router
from .packets import router as packets_router
from .desktop import router as desktop_router
from .sessions import router as sessions_router
from .account import router as account_router
from .privacy import router as privacy_router
from .token_read import router as token_read_router

app = FastAPI(title="Context OS API", version="0.1.0", docs_url=None, redoc_url=None)
app.include_router(auth_router)
app.include_router(memories_router)
app.include_router(uploads_router)
app.include_router(exports_router)
app.include_router(imports_router)
app.include_router(recovery_router)
app.include_router(extension_router)
app.include_router(captures_router)
app.include_router(manual_urls_router)
app.include_router(search_router)
app.include_router(organization_router)
app.include_router(exploration_router)
app.include_router(ai_settings_router)
app.include_router(ai_search_router)
app.include_router(ai_assistant_router)
app.include_router(ai_suggestions_router)
app.include_router(ai_analysis_router)
app.include_router(typed_memories_router)
app.include_router(api_tokens_router)
app.include_router(packets_router)
app.include_router(desktop_router)
app.include_router(sessions_router)
app.include_router(account_router)
app.include_router(privacy_router)
app.include_router(token_read_router)


@app.middleware("http")
async def private_response(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/v1/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/v1/health/live", tags=["health"])
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/health/ready", tags=["health"])
def readiness() -> dict[str, str]:
    try:
        with connection() as db:
            db.execute("SELECT 1")
    except (psycopg.Error, OSError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return {"status": "ok"}
