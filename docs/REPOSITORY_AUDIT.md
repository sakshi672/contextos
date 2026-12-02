# Repository audit ? 2026-11-29

## Evidence and scope

Inspected tracked source inventory, backend entry points, authentication, search, package configuration, extension documentation, tests, and current setup documentation. This is a source audit, not a complete behavioral or security certification. The working tree was clean at the start. No existing database or user content was modified.

The React/TypeScript/Vite web client calls `/v1` through a development proxy. `backend/contextos/main.py` mounts FastAPI routers for authentication, memories, uploads, imports/exports, search, organization, exploration, capture and AI. PostgreSQL migrations are in `backend/migrations`; a separate worker handles extraction and AI jobs. The Manifest V3 extension uses a revocable capture-scoped pairing credential. The original standard-library SQLite API was then in `server/` as a separate legacy prototype (since removed; `data/` is retained). `docs/ARCHITECTURE.md` and the top-level README previously described that prototype as current; they are not a reliable guide to the newer backend. See `backend/README.md` for the actual PostgreSQL setup and its stated limitations.

The code contains implementation paths for page and file capture, extraction/OCR, projects, tags, collections, relationships, timelines, annotations, import/export, AI retrieval, suggestions and source-linked assistance. Presence of code does not establish that all workflows work or meet product requirements. There is no desktop shell, desktop authentication contract, system-wide shortcut, context compiler, structured decision/correction memory, or session restoration in the inspected inventory. The extension credential cannot call account search: search depends on the web cookie session.

## Baseline checks

- `python -m unittest discover -s tests -v` using system Python: failed importing `test_postgres_api` because `uvicorn` is absent from that interpreter.
- `.venv\Scripts\python -m unittest discover -s tests -v`: five tests passed; PostgreSQL integration class skipped after connection timeout. Docker daemon was unavailable, so database-backed functionality was not verified.
- `npm.cmd run build`: TypeScript reached Vite, but Vite/esbuild could not read the parent directory under the sandbox. An approved unsandboxed retry passed (Vite 6.4.6).
- Native desktop tests: not applicable; no shell exists. No performance measurements were made.

## Material risks and blockers

1. The authenticated desktop-to-PostgreSQL search path cannot be integration-tested until the existing PostgreSQL service is running. Do not report Phase 1 as functional or verified on the strength of the legacy unauthenticated SQLite API.
2. A desktop credential and trust boundary must be implemented and tested before exposing memory search. Extension credentials are capture-scoped and must not be silently promoted. Account-scoped search currently requires an HTTP-only web session cookie.
3. The Rust toolchain is not on PATH. Tauri requires Rust and a Windows build environment; WebView2 availability has not been established. Electron would add a bundled runtime and dependencies. Neither has been built or tested here.
4. The existing backend documentation explicitly identifies production gaps, including rate limits, email verification and deployment controls. Security review and desktop credential storage are not complete.
5. The old README local commands target the legacy server whereas the current UI proxies `/v1` to the PostgreSQL API. Preserve `data/context.db`, PostgreSQL data, settings and the legacy snapshot; do not reinitialize or migrate them destructively.

## Manual Windows prerequisite

Start Docker Desktop and wait for its engine. From the repository, run `docker compose --env-file backend/.env up -d postgres` only if the existing settings already belong to the existing volume; do not rerun `local_db init` against existing data. Follow `backend/README.md` to start the API and worker, then rerun `.venv\Scripts\python -m unittest discover -s tests -v`. Resolve any failures before treating account isolation or desktop integration as verified.
