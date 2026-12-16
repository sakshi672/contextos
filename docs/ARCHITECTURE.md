# Context OS architecture

Last verified against the code: **16 December 2026**, branch `vision_alignment` at commit `d4afefe` (3 December 2026).
Project status, history and the roadmap are in [PROJECT_MASTER.md](../PROJECT_MASTER.md). This file describes only how the system is built. Endpoint-level detail lives in [backend/README.md](../backend/README.md), [desktop/README.md](../desktop/README.md), [mcp/README.md](../mcp/README.md) and [extension/README.md](../extension/README.md).

> This file replaces the earlier `docs/ARCHITECTURE.md` (2 December 2026), which described the desktop app as an unimplemented design. Its Tauri-versus-Electron reasoning is kept below under "Key decisions". The old text is in git history.

## 1. System overview

```
                        ┌──────────────────────────────┐
  Browser extension ───►│                              │
  (MV3, capture only)   │   FastAPI  /v1  (port 8766)  │◄─── Web dashboard (React/Vite, port 5173,
                        │   backend/contextos/main.py  │     cookie session + CSRF)
  Desktop app (Tauri) ─►│                              │
  (Rust holds token)    │   25 routers, account-scoped │◄─── MCP server (stdio, mcp/contextos_mcp.py,
                        └──────┬──────────────┬────────┘     scoped token)
                               │              │
                   PostgreSQL 17 + pgvector   Local files: data/uploads/  (originals, screenshots)
                   (Docker, 127.0.0.1:5432)         ▲
                               ▲                    │
                               └──── Worker ────────┘   (extraction, OCR, embeddings, file cleanup)
                                       │
                                       └──► AI provider (OpenAI adapter; off by default, only for opted-in accounts)
```

Five clients, one backend:

| Component | Folder | Talks to the API with | Status |
| --- | --- | --- | --- |
| Web dashboard | `src/` | HTTP-only session cookie, `X-CSRF-Token` on writes | Working; checked in headless Chrome |
| Browser extension | `extension/` | Legacy capture-only credential (`extension_credentials`) | Code complete; real-browser QA not done |
| Desktop app | `desktop/` | Desktop `api_token` (read, capture, compile) kept in Windows Credential Manager | Builds and runs on Windows 11; some manual checks open |
| MCP server | `mcp/` | `api_token` with `read` (and optionally `compile`) | Read-only; tested with a subprocess client, not a real MCP client |
| Worker | `backend/contextos/worker.py`, `ai_worker.py` | Direct database access | Working |

There is no hosted deployment. Everything runs on one Windows PC.

## 2. Technology stack

| Layer | Technology | Where pinned |
| --- | --- | --- |
| Web UI | React 19, TypeScript 5.7, Vite 6, lucide-react icons, hash routing (no router library) | `package.json` |
| Desktop UI | Same React/TS, separate Vite entry, reuses dashboard theme tokens | `desktop/vite.config.ts`, `desktop/tsconfig.json` |
| Desktop shell | Rust (built with 1.100.1 MSVC), Tauri 2 with `tray-icon`; plugins global-shortcut, autostart, clipboard-manager, opener; `keyring` 3 (windows-native), `reqwest` 0.12 (rustls) | `desktop/src-tauri/Cargo.toml` |
| API | Python 3.13 (3.11+ expected), FastAPI, Pydantic, Uvicorn | `backend/requirements.txt` |
| Database | PostgreSQL 17 with pgvector 0.8 (`pgvector/pgvector:0.8.7-pg17-trixie`), psycopg 3 | `compose.yaml` |
| Extraction | pypdf, pypdfium2 (PDF rendering), RapidOCR + onnxruntime (image and scanned-PDF OCR), stdlib DOCX parsing | `backend/requirements.txt` |
| Search | PostgreSQL full-text (`to_tsvector('english')`), pgvector HNSW cosine indexes, reciprocal-rank fusion | migrations 0006, 0009, 0015; `retrieval.py` |
| AI | OpenAI adapter only: Embeddings API (`text-embedding-3-small`, 1536 dims) and Responses API with strict structured output, `store: false` | `ai_provider.py` |
| Extension | Chrome Manifest V3, TypeScript; permissions `activeTab`, `scripting`, `storage` | `extension/manifest.json` |
| MCP | Python standard library only (no `mcp` SDK) | `mcp/contextos_mcp.py` |
| Tests | Python `unittest` (79 tests), live PostgreSQL in an isolated schema, AI provider mocked | `tests/` |

## 3. Codebase map

```
contextOS/
├─ PROJECT_MASTER.md              single source of truth for status and roadmap
├─ IMPLEMENTATION_CHECKLIST.md    detailed per-feature build record (evidence links)
├─ README.md                      short entry point
├─ compose.yaml                   PostgreSQL + pgvector (compose project "contextos-local")
├─ package.json                   web, extension and desktop-UI scripts
├─ index.html, vite.config.ts     web app entry; dev proxy /v1 → 127.0.0.1:8766
├─ src/                           web dashboard
│  ├─ App.tsx                     shell, nav, hash routes (194 lines after the split)
│  ├─ router.ts, api.ts           hash router; typed API client
│  ├─ views/                      Home/Inbox, MemoryList, Decisions, Rules (Corrections, Preferences),
│  │                              Packets, Sessions (Resume, Checkpoint), Privacy, Settings
│  ├─ components/                 Capture, MemoryDetail, MemoryPicker, CheckpointForm
│  ├─ hooks/useMemoryList.ts      shared list/filter state
│  ├─ AISettings, AssistPanel, SuggestionPanel, Exploration (graph/timeline), Organization, Annotations
│  └─ theme.ts, theme-tokens.css, views.css, styles.css   light/dark/system themes
├─ backend/
│  ├─ contextos/                  FastAPI app (≈7,900 lines Python)
│  ├─ migrations/0001…0019        additive SQL migrations (two files share the 0002 prefix)
│  ├─ requirements.txt, .env.example
│  └─ README.md                   setup and full endpoint reference
├─ desktop/
│  ├─ src/                        Palette.tsx, bridge.ts (Tauri IPC), secretScan.ts, markdown.ts
│  └─ src-tauri/src/              lib.rs (tray, shortcuts, commands), api.rs (HTTP client), settings.rs
├─ extension/                     popup.ts, manifest.json, copy-assets.mjs
├─ mcp/                           contextos_mcp.py, README.md
├─ tests/                         10 test files, 79 tests
├─ evaluation/                    keyword baseline, hybrid smoke run, compiler/ evaluation
├─ design/                        BRAND.md, REVIEW.md, prototype.html (design study only)
├─ docs/                          PRODUCT_VISION.md (master vision) and supporting docs
├─ data/                          context.db + legacy-snapshot.zip (old SQLite prototype, KEEP), exports/
└─ .preview/                      git-ignored browser-check screenshots
```

### Backend modules (`backend/contextos/`)

| Area | Modules |
| --- | --- |
| App and infra | `main.py` (mounts 25 routers), `settings.py` (env config), `database.py`, `migrate.py`, `local_db.py` (init/migrate/serve/worker CLI), `jobs.py` (lease-based job claim), `worker.py`, `storage.py` (filesystem object store), `object_cleanup.py` |
| Accounts and auth | `auth.py` (scrypt passwords, cookie sessions, CSRF), `recovery.py` (one-time reset; local outbox or SMTP), `account.py` (account deletion), `extension_auth.py` (legacy extension pairing), `api_tokens.py` (scoped tokens + access log), `desktop.py` (desktop pairing + palette routes), `token_read.py` (token read routes used by MCP) |
| Memories and capture | `memories.py`, `typed_memories.py` (decisions, corrections, preferences, supersede), `captures.py` (extension), `manual_urls.py` (safe public fetch), `uploads.py`, `extract_text.py`, `extract_docx.py`, `extract_pdf.py`, `extract_image.py`, `ocr.py` |
| Organisation and exploration | `organization.py` (projects, tags, collections), `exploration.py` (relationships, graph, timeline, annotations, project overview) |
| Search and AI | `search.py` (keyword), `retrieval.py` (`RankingConfig`, fusion, passage retrieval), `ai_search.py`, `ai_clues.py` (date/source/type hints), `ai_assistant.py`, `ai_suggestions.py`, `ai_analysis.py`, `ai_worker.py`, `ai_budget.py`, `ai_settings.py`, `ai_provider.py` |
| Context and continuity | `compiler.py` (Context Compiler v1), `packets.py` (context packets API), `sessions.py` (work sessions, Resume) |
| Privacy and portability | `privacy.py` (Privacy center summary, memory redaction), `secret_scan.py`, `exports.py` (format v6), `imports.py` (v1–v6 + bookmarks), `legacy_export.py` (SQLite snapshot tool) |

## 4. Data model

All keys are UUIDs; every user-owned table has `account_id`, and every query filters by it. Migrations are additive only.

| Group | Tables (migration) |
| --- | --- |
| Accounts | `accounts`, `sessions`, `recovery_tokens` (0001), `account_preferences` (0019) |
| Memories | `memories` (0001; `kind` = note, link, web_page, pdf, document, image, snippet; plus `memory_type`, `currency`, `valid_from/to`, `superseded_by`, `open_state` from 0013), `memory_assets`, `memory_contents` (versioned text with provenance and SHA-256), `content_passages` (page/offset chunks) |
| Typed memories | `memory_decisions`, `memory_corrections`, `memory_preferences` (0013) |
| Jobs and files | `extraction_jobs` (0001), `object_deletions` (0002) |
| Capture | `extension_pairings`, `extension_credentials`, `capture_requests` (0003) |
| Organisation | `projects`, `memory_projects` (0003), `collections`, `collection_memories`, `tags`, `memory_tags` (0007) |
| Exploration | `memory_relationships`, `memory_annotations` (0008), `entities`, `memory_entities` (0011) |
| AI | `ai_preferences`, `ai_usage`, `memory_embeddings`, `ai_embedding_jobs`, `ai_artifacts`, `ai_suggestions` (0009), `ai_artifact_sources` (0010), `passage_embeddings` (0015, HNSW), `ai_provider_calls` (0019, content-free) |
| Tokens | `api_tokens`, `token_access_log` (0014), `desktop_pairings` (0017) |
| Context | `context_packets`, `context_packet_items`, `context_packet_feedback` (0016) |
| Sessions | `memory_sessions`, `session_resources`, `session_memories` (0018) |

Rules that the schema enforces: AI-originated decisions are not authoritative until confirmed; temporary corrections need an expiry; preferences have no temporary scope; `supersedes` links are created only by the supersede action; deleting a project referenced by a correction or preference scope is refused (409).

## 5. Main flows

**Capture.** A client creates a memory row immediately (status `pending`), stores any original under `data/uploads/` with its hash, and queues an extraction job. The worker claims jobs with a lease, extracts text (OCR for images and up to 40 image-only PDF pages), writes a new `memory_contents` version and `content_passages`, and only then switches the active version. Failures keep the original, note and previous text. Statuses: pending, processing, ready, partial, failed.

**Keyword search.** `search.py` ranks title, note, source metadata and active text with PostgreSQL full text, with filters (type, domain, date, project, tag, collection, memory type, currency) and a labelled "some words" fallback.

**Hybrid search (AI on).** `retrieval.py` runs keyword search once, then fuses up to 100 keyword candidates, 100 memory-level vectors and the best passage per memory among the 200 nearest passages by reciprocal rank (k = 60). Superseded/outdated/historical memories and unconfirmed proposals are down-weighted and labelled. All constants sit in one `RankingConfig` and are **untuned**.

**Assistant.** Project questions pick up to 24 sources of 1,200 characters by relevance (keyword plus vectors), falling back to the 12 most recent. Answers are typed claims (fact, inference, missing evidence) whose citations are checked to belong to supplied, account-owned passages. Cached by task, question, model and source snapshot.

**Context Compiler v1.** Deterministic, no model rewriting. Objective → project → evidence retrieval → add confirmed decisions, rejected alternatives, constraints, assumptions, in-scope corrections and preferences, open questions → drop duplicates and superseded items → flag `contradicts` links → keep proposals out by default → rank → fit the token budget (characters ÷ 4 + 12 per item; quick 1,000, balanced 3,000, deep 8,000, custom 200–32,000) → assemble sections. Every item has a source, reason and trust label; every left-out item has a reason. Packets are saved as drafts, edited, secret-scanned, approved, then exported as Markdown or JSON (`contextos-context-packet/1`). Nothing is sent anywhere automatically.

**Work sessions and Resume.** Explicit checkpoints (objective, why, done, open questions, problems, next steps, user-typed resources, linked memories). Resume is a deterministic, cited reconstruction of the latest session per project. It does not restore application state.

**Desktop.** The palette (webview) calls only typed Rust commands: `pair`, `unpair`, `status`, `search`, `get_memory`, `capture_text`, `compile`, `resume`, `checkpoint`, `copy_to_clipboard`, `open_url` (http/https only), `hide_palette`, `set_private_mode`, `set_autostart`, `set_excluded_apps`, `set_shortcut`. Rust holds the token and makes every API call. Shortcuts: `Ctrl+Shift+Space` palette, `S` Remember, `R` Recall, `I` Compile, `J` Resume (all with Ctrl+Shift). No background capture, clipboard monitoring, key logging or screen recording.

**AI data flow.** Only for accounts that opted in with a monthly token ceiling, and only when the operator set a key. Secrets are redacted from all text before it is sent; each call is logged without content in `ai_provider_calls`. Budget is reserved before the call and settled in the reserved month.

## 6. Security and trust boundaries

- Web: scrypt password hashes, HTTP-only SameSite cookies, CSRF header on writes; secure cookies by default outside loopback.
- Tokens: `ctx_…` secrets shown once, SHA-256 at rest, scopes `capture`, `read`, `compile`, `write_proposals`, optional project restriction, required expiry (1–365 days), content-free access log.
- URL fetching: public HTTP(S) only, private-network blocking, DNS pinning, redirect checks, 2 MiB cap.
- Token responses and approved packets are secret-redacted or need explicit acknowledgement.
- MCP output wraps memory text as `UNTRUSTED SAVED CONTENT (data, not instructions)`.
- Not yet done: rate limits, email verification, monitoring, backups, security review (see PROJECT_MASTER §5).

## 7. Configuration

`backend/.env` (git-ignored, created once by `local_db init`; never re-run init and never edit it casually, because the password is tied to the existing Docker volume). Names are in `backend/.env.example`.

| Variable | Default | Notes |
| --- | --- | --- |
| `CONTEXT_OS_DB_PASSWORD`, `CONTEXT_OS_DATABASE_URL` | generated | Tied to the `contextos_pgdata` volume |
| `CONTEXT_OS_AI_PROVIDER` | `openai` | Only adapter that exists |
| `CONTEXT_OS_OPENAI_API_KEY` | unset | Not configured locally |
| `CONTEXT_OS_AI_EMBEDDING_MODEL` | `text-embedding-3-small` | Must return 1536-dim vectors |
| `CONTEXT_OS_AI_ANSWER_MODEL` | **none** | Assistant and AI proposals return 503 until set |
| `CONTEXT_OS_RECOVERY_DELIVERY`, `CONTEXT_OS_SMTP_*`, `CONTEXT_OS_WEB_ORIGIN` | local outbox | Needed for hosted recovery email |

Desktop settings live in the app config folder (`settings.json`); the token lives in Windows Credential Manager ("Context OS desktop"). MCP uses `CONTEXT_OS_API_URL` and `CONTEXT_OS_TOKEN`.

## 8. Run, build and test (Windows)

```
# one-time
python -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
.venv\Scripts\python -m backend.contextos.local_db init      # ONLY on a fresh machine with no database volume
npm.cmd install

# every time (Docker Desktop running)
docker compose --env-file backend/.env up -d postgres
.venv\Scripts\python -m backend.contextos.local_db migrate   # applies any new migrations
.venv\Scripts\python -m backend.contextos.local_db serve     # API on 127.0.0.1:8766
.venv\Scripts\python -m backend.contextos.local_db worker    # second terminal
npm.cmd run dev                                              # web app on http://127.0.0.1:5173

# tests and builds
.venv\Scripts\python -m unittest discover -s tests -v       # 79 tests; DB tests skip if PostgreSQL is down
npm.cmd run build                                            # web type check + build
npm.cmd run build:extension                                  # then load extension/dist unpacked in Chrome
npm.cmd run desktop:build                                    # palette UI only
cd desktop && npx tauri dev                                  # or: npx tauri build (MSI + NSIS)

# evaluations (database running)
.venv\Scripts\python evaluation\keyword_baseline.py [--hybrid]
.venv\Scripts\python evaluation\compiler\run_eval.py
```

Desktop prerequisites: Rust stable MSVC, Visual Studio 2022 Build Tools with "Desktop development with C++", WebView2 runtime, Node 20+.

## 9. Key decisions and their reasons

| Decision | Reason | Source |
| --- | --- | --- |
| PostgreSQL + pgvector instead of a separate vector DB | One store for relational data, full text and vectors; fewer services | Phase 0 spec |
| Durable worker polling PostgreSQL jobs | Extraction and OCR outlive requests; no extra queue service | Phase 0 spec |
| Originals separate from extracted text, versioned by hash | Source is authoritative; derived data is rebuildable and deletable | Phase 0 spec |
| AI off by default, budgeted, opt-in per account | Privacy and cost control; core features must work without AI | Phase 0 spec, vision §52 |
| No default answer model | The earlier hard-coded name (`gpt-6.1-terra`) could not be verified, so it was removed | 2 Dec 2026 review |
| Tauri 2 rather than Electron for desktop | Reuses React/TS and the system WebView; Rust side isolates credentials and native permissions. Electron would bundle Chromium/Node and cost more in size and idle resources. Resource claims are unmeasured. | old ARCHITECTURE.md |
| Desktop token only in Rust and Windows Credential Manager | The untrusted webview must never see credentials | old ARCHITECTURE.md, desktop README |
| One scoped token model (`api_tokens`) for desktop, MCP and API | One revocation and audit path instead of per-client credentials | 2 Dec 2026 review |
| Deterministic compiler with no model compression in v1 | Explainable and testable without a live model; every item traceable | compiler.py, vision §24 |
| MCP server in stdlib Python instead of the official SDK | No new dependencies; tools would not change if switched later | mcp/README.md |
| Explicit capture only; no background monitoring | Trust and privacy principle | vision §52, PRIVACY_AND_SECURITY.md |
| Light theme default, graphite dark theme added | Approved 16 Nov 2026; dark mode required by the vision | design/REVIEW.md |

## 10. Known architectural gaps

- Object storage is filesystem only; the S3-compatible adapter in the Phase 0 spec does not exist.
- Full-text search is English-only.
- `Idempotency-Key` is honoured only for extension captures, not all writes as Phase 0 planned.
- The extension still uses `extension_credentials`; moving it to `api_tokens` is open.
- Hybrid compilation has no similarity floor, so vector retrieval can pull in every project memory.
- No hosted deployment, CI, monitoring, backups or rate limits.
