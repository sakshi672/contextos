# Context OS implementation checklist

This is the single build checklist for Context OS. It follows the priority order in [the product vision, section 69](docs/PRODUCT_VISION.md): Foundation, Universal desktop layer, Core differentiation, Work continuity, Advanced intelligence, and Platform expansion. The vision describes the whole product; this file records what has been built, how it was verified, and what is next. Build in validated phases rather than attempting the whole vision at once.

Mark a box `[x]` only when the task is implemented and its stated behavior has been verified. Keep unfinished work as `[ ]`. Add a short link or note beside a completed item when the evidence is not obvious from the code. Preserve existing user data: migrations are additive, and `data/context.db`, `data/legacy-snapshot.zip`, and the PostgreSQL volume are never dropped or reinitialized.

## 1. Foundation

The existing web app, browser extension, and FastAPI/PostgreSQL backend: memory system, capture, retrieval, projects, source preservation, and the AI assistant.

### Architecture, design, and decisions (verified)

- [x] Confirm launch scope and supported browsers: Chrome/Chromium extension plus responsive web app. See [Phase 0 specification](docs/PHASE_0_SPEC.md).
- [x] Choose and document the frontend, backend, database, job processing, and file storage stack. See [Phase 0 specification](docs/PHASE_0_SPEC.md).
- [x] Define the hosted account model, user data boundaries, deployment environment, and backup approach. Provider and region are chosen before staging. See [Phase 0 specification](docs/PHASE_0_SPEC.md).
- [x] Define launch file formats, upload limits, URL capture limits, and extraction failure behavior; the memory schema, source provenance, content versions, and derived-data lifecycle; the extension capture contract; the AI provider boundary, consent, defaults, and cost limits; and export/deletion semantics. See [Phase 0 specification](docs/PHASE_0_SPEC.md).
- [x] Create a small representative corpus and retrieval queries for search evaluation. See [seed cases](evaluation/seed_cases.json).
- [x] Design an original Context OS identity and light-theme design system, with high-fidelity prototypes of Search, Library, Memory detail, and extension save feedback, reviewed across populated, empty, loading, error, hover, focus, and small-screen states. See [brand direction](design/BRAND.md), [interactive prototype](design/prototype.html), and [visual review notes](design/REVIEW.md).
- [x] Run the first local prototype (React/Vite with a standard-library Python API and SQLite FTS5). That prototype served its purpose, was snapshotted read-only to `data/legacy-snapshot.zip` (see [snapshot test](tests/test_legacy_export.py)), and its code has since been removed; the web app runs on the PostgreSQL backend.

### Core memory platform (verified)

- [x] Scaffold React/TypeScript, the typed API client, FastAPI/Pydantic validation, PostgreSQL migrations, and durable background jobs. See [backend setup](backend/README.md) and [Docker Compose](compose.yaml).
- [x] Versioned FastAPI service with liveness and database-readiness endpoints. See [API entry point](backend/contextos/main.py).
- [x] Account creation, sign-in, sign-out, cookie sessions with CSRF checks, and one-time password recovery that revokes sessions. Local development uses an ignored recovery inbox; hosted SMTP is configurable.
- [x] Enforce account ownership on every memory, file, search, organization, exploration, capture, export/import, and AI endpoint, with cross-account tests in the [live PostgreSQL suite](tests/test_postgres_api.py).
- [x] Persistent note, link, pasted-text, document, image, PDF, webpage, and browser-capture memories with title, URL or original-file reference, dates, user note, and processing status.
- [x] Store originals separately from extracted text with explicit provenance, content version, and hash.
- [x] Library screen with count, sorting, file-type filter, pagination, and source/status indicators; Memory detail with original source access, metadata, notes, and processing feedback. See [web app](src/App.tsx).
- [x] Account ZIP export (version 3) with source metadata, originals, extracted text, notes, organization, relationships, and annotations; import of versions 1–3 and Netscape bookmark HTML with duplicate and failure reporting. See [export format](docs/EXPORT_FORMAT.md) and round-trip tests.
- [x] Permanent deletion of records, extracted text, search data, embeddings, generated content, relationships, annotations, and originals, with transactional, retried object cleanup.
- [x] Live PostgreSQL tests in an isolated schema for ownership, persistence, export/import, recovery, malformed inputs, and deletion retries.

### Capture (verified, except browser QA)

- [x] Manifest V3 Chrome/Chromium extension using `activeTab`, `scripting`, and `storage`, paired through a ten-minute code and a revocable, 90-day capture-scoped credential. See [extension setup](extension/README.md).
- [x] One-click current-tab save with up to 2 MiB of readable visible text; in-progress, saved, duplicate, metadata-only, and error feedback; note and project editing; optional visible screenshot (20 MiB limit); link to the saved memory.
- [x] Text collector that skips form controls and values, contenteditable, hidden/inert/aria-hidden elements, and script/style content.
- [x] Repeated identical captures return the prior memory with `already_saved`; restricted pages keep a metadata-only record with a reason and retry.
- [x] Manual public-URL capture with private-network blocking, bounded fetch, and title/author/date/image metadata.
- [x] Notes and pasted-text snippets as versioned, editable, searchable user content.
- [x] TXT/Markdown (10 MiB), DOCX (25 MiB), PDF (50 MiB, 200 pages, page references), and PNG/JPEG/WebP (20 MiB) upload with worker extraction, OCR for images and up to 40 image-only PDF pages, and partial/failed states.
- [x] Durable extraction jobs with pending/processing/ready/partial/failed statuses, and reprocessing that keeps originals, prior text, and notes on failure.

### Retrieval and projects (verified)

- [x] Keyword search over titles, extracted text, notes, and source metadata, with match reasons and a labeled partial-word fallback.
- [x] Filters for type, domain, capture date, project, tag, and collection; search within a project; filters kept across result/detail navigation.
- [x] Projects, tags, and collections with multi-assignment and no duplication of memories.
- [x] Clear no-result, ambiguous-query, extraction-gap, and deleted-item states.
- [x] Keyword retrieval baseline on the Phase 0 corpus: six synthetic cases reach the expected item within two results (five rank first). See [baseline results](evaluation/keyword_baseline_results.json).
- [x] Manual relationships with type, explanation, and provenance; graph view with a list alternative; saved-item timeline; project overview pages; text- and page-anchored annotations flagged when the source changes.

### AI assistant (implemented with mocked provider)

- [x] Retryable embeddings for new or changed content with a documented provider, usage limit, and retry behavior (provider mocked in tests; no live key configured).
- [x] Hybrid search labels semantic matches, shows snippets, and offers a separate keyword-ranked set when similarity is weak.
- [x] Reviewable related-memory, project-association, typed-relationship, named-entity, and recurring-theme suggestions with quoted evidence and reversal.
- [x] Project questions, single-source summaries, multi-source comparisons, and grounded ideas, with claims linked to memory and passage/page, and source facts, inference, and missing evidence distinguished.
- [x] Cache safe repeated operations and invalidate cached output when source text changes.
- [x] AI can be disabled; core capture, library, projects, graph, timeline, and keyword search stay functional.

### Foundation work still open

- [x] Add memory types beyond source kinds (backend): `memory_type` content/decision/correction/preference/question/assumption/task/session, decision, correction, and preference detail tables, `open_state` for questions/assumptions/tasks, account-scoped CRUD with confirm/disable, and `memory_type` filters on list and search. AI-originated items start as proposals and are not authoritative until confirmed (database-enforced for decisions); temporary corrections need an expiry, cannot be edited into a permanent scope, and preferences have no temporary scope. See [migration 0013](backend/migrations/0013_memory_model.sql), [typed memory API](backend/contextos/typed_memories.py), and [memory-model tests](tests/test_memory_model.py).
- [x] Memory-type UI: Decisions (status/project filters, form, confirm, supersede-by, history chain), Corrections and Preferences (scope picker, required expiry for temporary, confirm, enable/disable, delete, in-effect reason), question/assumption/task/session notes with an open/resolved toggle, and memory-type filters. See [views](src/views). Checked in headless Chrome with a throwaway account; screenshots in the git-ignored `.preview/step5/`.
- [x] Add temporal status and supersession (backend): `currency` current/superseded/outdated/historical, `valid_from`/`valid_to` on memories and relationships, and `POST /v1/memories/{id}/supersede`, which records `superseded_by` and a `supersedes` link in one transaction and rejects self-references, cycles, and cross-account IDs. Superseded memories stay readable and listed, with a `currency` filter. See [memory-model tests](tests/test_memory_model.py).
- [x] Hybrid search down-weights and labels superseded, outdated, and historical memories and unconfirmed typed proposals; assistant project questions exclude superseded/outdated memories unless history is requested, then mark them historical. Weights are in one untuned `RankingConfig` ([retrieval.py](backend/contextos/retrieval.py)). See [retrieval tests](tests/test_retrieval.py).
- [x] Show temporal status, validity, superseded-by links, and trust labels (superseded, outdated, unconfirmed) in memory detail, lists, and search results, with a status-in-time filter and a supersede action. Checked in headless Chrome with a throwaway account; screenshots in the git-ignored `.preview/step5/`.
- [x] Apply the same current-knowledge preference in the context compiler: superseded and outdated items are left out with a reason, or labelled historical on request. See [compiler tests](tests/test_compiler.py).
- [x] Add relationship types `supersedes`, `corrects`, `depends_on`, `resolves`, `derived_from`, `belongs_to`, `mentioned_in`, `resulted_in`, and `associated_with`, and entity types `project`, `idea`, `technology`, and `event`, with database checks, API validation, AI-proposal validation (evidence-checkable types only; never `supersedes`), and export/import. `supersedes` is created only by the supersede action. See [memory-model tests](tests/test_memory_model.py).
- [x] Display and filter the new relationship types in the graph and list views with readable labels, edge labels, and validity dates; `supersedes` is shown but only created by the supersede action.
- [x] Add one scoped, revocable, hashed-at-rest token model for extension, desktop, MCP, and API clients: `api_tokens` with `capture`/`read`/`compile`/`write_proposals` scopes, optional project restriction, required expiry, a content-free `token_access_log`, web-session create (secret shown once)/list/revoke/access-log endpoints, and a `token_session(scope)` dependency used by the first token-authenticated read routes. Deleting a memory removes its ID from the log. See [migration 0014](backend/migrations/0014_api_tokens.sql), [token API](backend/contextos/api_tokens.py), and [memory-model tests](tests/test_memory_model.py).
- [ ] Move the browser extension's pairing credential onto `api_tokens` (capture scope) without breaking existing paired extensions, then retire `extension_credentials`.
- [x] Token management in Settings: create (name, client, scopes, optional projects, expiry), secret shown once with copy, list, revoke, and an access log of routes, time, and memory titles (never content). Checked in headless Chrome with a throwaway account; screenshots in the git-ignored `.preview/step5/`.
- [x] Store passage-level embeddings with an HNSW cosine index ([migration 0015](backend/migrations/0015_passage_embeddings.sql)): PDF pages and offset-anchored chunks of other saved text, embedded in budgeted batches, skipped when unchanged, re-queued on content change, and removed on deactivation, deletion, or derived-data deletion. Hybrid search fuses keyword, memory-level, and best-passage matches in one keyword pass and returns the passage snippet and page. Verified with a mocked provider in [retrieval tests](tests/test_retrieval.py).
- [ ] Measure passage-level recall and latency against memory-level vectors with a real embedding model and a representative library.
- [x] Select assistant sources for project questions by relevance (passage and note keyword matches fused with passage and memory vectors), within 24 sources of 1,200 characters, with `source_selection` reported and the cache keyed by the selected sources. Summaries, comparisons, and ideas keep explicit selections. See [retrieval tests](tests/test_retrieval.py).
- [x] The assistant panel states how its sources were selected (relevance, recent fallback, or your selection) and marks historical sources.
- [ ] Per-source explanation of why each individual passage was chosen.
- [x] Make the AI provider and models configurable per deployment: `CONTEXT_OS_AI_PROVIDER` selects an adapter implementing `embed_many`/`generate`, `CONTEXT_OS_AI_EMBEDDING_MODEL` defaults to `text-embedding-3-small`, and `CONTEXT_OS_AI_ANSWER_MODEL` has no default, so answers report unavailable until it is set. See [AI notes](docs/PHASE_6_AI.md) and [retrieval tests](tests/test_retrieval.py).
- [ ] Optional per-account provider/model choice and a second (local) provider adapter.
- [x] Fix the AI budget month boundary: `reserve` returns its month and every `settle`/`refund` uses it. A frozen-clock test crosses midnight UTC on 1 December in [retrieval tests](tests/test_retrieval.py).
- [ ] Complete hybrid retrieval that combines partial clues (meaning, entities, approximate dates, source, image text) with filters preserved; evaluate vague-memory queries on the Phase 0 corpus against the keyword baseline with a live provider. (The `--hybrid` evaluation run with a fake embedding only exercises the code path; see [evaluation](evaluation/README.md).)
- [x] Deleting a project that corrections or preferences are scoped to is refused with a clear 409 until they are re-scoped or deleted, so no scope points at a missing project. See [retrieval tests](tests/test_retrieval.py).
- [ ] Show currency cost limits and complete the provider data-retention review before private content is sent; prohibit training on private memories without explicit consent.
- [ ] Test assistant citations for factual support with a live provider (identity, isolation, disabled, and over-budget states already pass).
- [x] Dark theme from the graphite palette: tokenised colors (`src/theme-tokens.css`, `src/views.css`), Light/Dark/Match system in Settings stored in localStorage, text colors checked to at least 4.5:1 on dark surfaces. Checked in headless Chrome with a throwaway account; screenshots in the git-ignored `.preview/step5/`. The extension popup remains light only.
- [x] Split `src/App.tsx` into hash-routed views (Home, Inbox, Memories, Search, Projects, Graph, Timeline, Decisions, Corrections, Preferences, Settings) with shared hooks (`useMemoryList`, `useCapture`) and a `MemoryDetail` component; filters, Ctrl/Cmd+K, and `?memory=` links still work.
- [x] Export format version 4 includes memory type, open state, temporal status and supersession, decision/correction/preference details, and relationship validity; import remaps project scopes and supersession, rejects mistyped details and cycles, and still accepts versions 1–3. See [export format](docs/EXPORT_FORMAT.md) and [memory-model tests](tests/test_memory_model.py).
- [ ] Extend export/import to approved entities and AI suggestions; add Markdown and JSON export alongside the ZIP.
- [ ] Add extra capture formats (for example PPTX, XLSX/CSV, EPUB, HTML files, and audio/video transcripts), each with limits, extraction, failure states, and tests.
- [ ] Add first-run onboarding: account setup, extension pairing, first capture, first search, and AI opt-in explained.

## 2. Universal desktop layer

A native, Windows-first desktop utility (Tauri 2, see [architecture](docs/ARCHITECTURE.md)) with global shortcuts, a floating command palette, cross-application capture, and contextual recall.

- [x] Server side of desktop pairing: one-use 10-minute codes exchanged for a revocable desktop `api_token` (read, capture, compile; 90 days), plus token-scoped palette routes (search with trust labels, memory preview with related memories, quick text capture with provenance, compile, self-revoke). Tested for one-use, expiry, revocation, scopes, project restriction, isolation, and access logging in [desktop tests](tests/test_desktop.py); desktop devices are listed and revocable in Settings.
- [x] Desktop client stores the credential in Windows Credential Manager (entry “Context OS desktop” per server URL) and removes it on Unpair, which also revokes the token; the webview never sees the token and makes no API requests itself — checked on Windows 11 on 3 December 2026 by driving the running app (WebView2 DevTools for the palette, Win32 calls for shortcut, Esc, and window close); see [desktop/README.md](desktop/README.md).
- Desktop shell status: built with Rust 1.100.1 (MSVC) and Tauri 2; `tauri build` produces an MSI and an NSIS installer. Items that need a person at the screen (tray clicks, multi-monitor, display scaling, focus return) are listed in [desktop/README.md](desktop/README.md).
- [ ] Tauri desktop tray utility: hide on close, explicit quit, visible connection and sign-in state.
- [x] Keyboard-first floating palette with real account-scoped search (Recall), preview, Remember, Compile with copy after review, Resume and checkpoints, private mode, autostart toggle, and http(s)-only open — checked on Windows 11 on 3 December 2026 by driving the running app (WebView2 DevTools for the palette, Win32 calls for shortcut, Esc, and window close); see [desktop/README.md](desktop/README.md).
- [x] Global shortcuts (`Ctrl+Shift+Space` opens and focuses the palette; `Esc` hides it; closing hides instead of quitting). With `Ctrl+Shift+Space` held by another process, the app shows a visible conflict message and keeps its other shortcuts; reassigning to a taken combination keeps the working one — checked on Windows 11 on 3 December 2026 by driving the running app (WebView2 DevTools for the palette, Win32 calls for shortcut, Esc, and window close); see [desktop/README.md](desktop/README.md).
- [ ] Explicit cross-application capture of selected text, clipboard, screenshots, and the active window's source, with exclusions.
- [ ] Contextual recall from the palette based on the current application or document.
- [ ] Manual verification on Windows of tray, shortcut, focus, multi-monitor, and DPI behavior.

## 3. Core differentiation

Active context awareness, the Context Compiler, context injection, and decision, correction, and temporal memory.

- [ ] Active context signals: permitted, user-visible signals (active app, window title, URL, selected project) with per-app exclusions and a pause control; no background content capture without consent.
- [x] Context compiler v1 ([compiler.py](backend/contextos/compiler.py)): deterministic pipeline that works with AI off; retrieves evidence (keyword, plus passage/memory vectors when AI is on) within the account and project, adds confirmed decisions, rejected alternatives, constraints, assumptions, in-scope corrections and preferences (global, project, caller app, task), and open questions; drops duplicates and superseded items, flags `contradicts` links and references to replaced decisions, keeps proposals out by default, and fits a token budget (characters ÷ 4 + 12 per item) keeping decisions and corrections first. Every item has its source, reason, and trust label; left-out items have a reason. See [compiler tests](tests/test_compiler.py).
- [ ] Compression (summarising long sources) — not in v1; any model-based compression must be opt-in, budgeted, labelled as generated, and keep citations.
- [x] Context packets ([migration 0016](backend/migrations/0016_context_packets.sql), [API](backend/contextos/packets.py)): saved drafts grouped into vision §25 sections (empty ones omitted); include/exclude, edit text, reorder, edit objective; approve; delete; content-free editing feedback; included in account export version 5 and deleted with their memories. Context packets view and a “Compile context for this project” entry on project pages. Checked in headless Chrome; screenshots in the git-ignored `.preview/step6/`.
- [x] Context transfer v1: copy as Markdown (numbered source citations) or JSON (`contextos-context-packet/1`) and download, only after approval; nothing is sent automatically. A `compile`-scoped token can compile and read packets within its projects, with secrets redacted and every request in the access log. Checked in headless Chrome; screenshots in the git-ignored `.preview/step6/`.
- [ ] Browser-extension and desktop insertion of approved packets, with a record of where each was pasted.
- [x] Evaluation harness for the compiler on a synthetic corpus against keyword, hybrid, recency top-k and naive concatenation ([results and limitations](evaluation/compiler/README.md)). On this set the compiler keeps required decisions/corrections and avoids stale and unconfirmed items, but at a tight budget covers fewer relevant sources than keyword top-k.
- [ ] Evaluate the compiler on real libraries, with a real embedding model, downstream AI task quality, and user editing effort.
- [ ] Decision memory: capture decisions with reasoning, alternatives, and status, and link them to the memories that informed them.
- [ ] Correction memory: offer to remember a user correction of an AI or prior assumption and apply it in later compilation.

## 4. Work continuity

Session capture, Resume, project state, and interruption recovery.

- [x] Work sessions ([migration 0018](backend/migrations/0018_work_sessions.sql), [API](backend/contextos/sessions.py)): explicit checkpoints with objective, why, reason, done, open questions, problems, next steps, user-typed resources (http(s) links or plain-text paths, never read by the server), and links to memories; list, edit, end, delete; Checkpoint in the header and on project pages; included in export version 6 and deleted with the memory. See [session tests](tests/test_sessions.py). Checked in headless Chrome; screenshots in the git-ignored `.preview/step8/`.
- [x] Resume: a deterministic, cited reconstruction of the latest session (what, why, done, problem, decisions changed since the previous session, unresolved items, resources, next steps, memories added since) per project, with links that open only on click, a Home “Resume <project>” banner, and a “Where you left off” section in compiled context packets. See [session tests](tests/test_sessions.py). Checked in headless Chrome; screenshots in the git-ignored `.preview/step8/`.
- [x] Desktop palette Resume and checkpoint form — checked on Windows 11 on 3 December 2026 by driving the running app (WebView2 DevTools for the palette, Win32 calls for shortcut, Esc, and window close); see [desktop/README.md](desktop/README.md). (`Ctrl+Shift+J` registration verified; its key press was not separately simulated.)
- [ ] Optional AI session summary (labelled as generated).
- [ ] Project state: a current-state view per project built from active decisions, open questions, and tasks.
- [x] Interruption recovery v1: quick checkpoints before meetings, breaks, switches, or the end of the day, and a reconstruction that states it does not restore application state or unsaved work. Reopening is limited to clicking saved web links.
- [ ] Reopening local files, folders, or workspaces from the desktop app.

## 5. Advanced intelligence

Rediscovery, contradiction detection, knowledge gaps, cross-project connections, and a living knowledge graph.

- [ ] Intelligent rediscovery: resurface relevant past memories at useful moments, with controls and reasons.
- [ ] Contradiction detection between memories and decisions, with quoted evidence and user review.
- [ ] Knowledge gap detection: identify unanswered questions and missing evidence in a project.
- [ ] Cross-project connections with review and provenance.
- [ ] Living knowledge graph that updates as memories are superseded, corrected, or resolved.

## 6. Platform expansion

MCP, APIs, a developer SDK, synchronization, and team and organizational memory.

- [x] Read-only MCP server ([mcp/](mcp/README.md)): stdio, no third-party dependencies, tools for search, memory, related memories, projects, project context, compile, decisions, current decisions, preferences, corrections, and recent sessions, all through scoped token routes with project restriction and access logging; memory text labelled as untrusted. Tested with a subprocess client in [MCP tests](tests/test_mcp.py).
- [ ] MCP write tools (`add_memory`, `propose_decision`, `propose_correction`) as proposals under `write_proposals`, and a check with a real MCP client such as Claude Desktop.
- [ ] Portable context passport: a user-controlled, scoped bundle of preferences, decisions, and project context usable across AI tools.
- [ ] Documented external API and developer SDK.
- [ ] Optional encrypted cross-device synchronization.
- [ ] Shared project spaces, team context, and organizational memory.

## Trust, privacy, and release readiness

Applies across all priorities and must pass before a public launch.

- [x] Privacy center: stored counts and original-file size, derived data, AI provider calls per month and which memories were sent (no content), active tokens and desktop devices with one-click revoke, recent token requests, AI off with derived-data deletion, secret flags, export, and account deletion. See [privacy tests](tests/test_privacy.py). Checked in headless Chrome; screenshots in the git-ignored `.preview/step9/`.
- [x] Account deletion with password and typed confirmation removes every row the account owns and its original files; a test enumerates every table with an `account_id` column. Checked in headless Chrome; screenshots in the git-ignored `.preview/step9/`.
- [x] Secret scan before transfer: packets are scanned for likely private keys, cloud/API/GitHub/Slack tokens, JWTs, passwords in URLs or assignments, and Luhn-valid card numbers; approval needs redaction or explicit acknowledgement, “Redact all” replaces findings, and token responses are always redacted. See [compiler tests](tests/test_compiler.py).
- [x] Secrets are redacted from all text sent to the AI provider (embeddings, search queries, answers, analysis, compile objectives), with a content-free record of each call and its redaction count; optional secret flags on saved memories offer a redacted copy while keeping the earlier version. See [privacy tests](tests/test_privacy.py).
- [ ] Detection of personal data beyond secrets, and automatic redaction at capture time.
- [x] Access log visible to the user: per-token request log (Settings) and recent token requests plus AI provider calls (Privacy center), without content.
- [ ] Rate limits and abuse protection on authentication, recovery, uploads, URL fetching, capture, and AI routes.
- [ ] Email verification at registration.
- [ ] Monitoring and safe error handling without logging raw private content.
- [ ] Backups with a verified test restore and a documented procedure.
- [ ] Security review of authentication, authorization, uploads, URL fetching, extension messaging, desktop credentials, and AI data flow.
- [ ] Real-browser extension QA in Chrome/Chromium on ordinary, dynamic, restricted, and signed-in pages and repeated captures; confirm hidden/form text is absent, screenshots match the visible area, and the popup is polished. See [manual matrix](extension/README.md).
- [ ] Apply the visual system consistently and review it at desktop and small-screen sizes with dense and empty data.
- [ ] Accessibility: keyboard navigation, focus order, contrast, reduced motion, screen-reader labels, and graph alternative.
- [ ] Performance testing with a representative library size, with documented limits.
- [ ] End-to-end tests for capture, extraction, search, projects, deletion/export, and assistant citations.
- [ ] Extension store listing, permissions description, and privacy disclosures.
- [ ] Production hosting, domain, TLS, migrations, and deployment/rollback procedure, plus a staging walkthrough of the full journey.
- [x] User help for saving, finding, exporting, deleting, and AI settings. See [user guide](docs/USER_GUIDE.md).
- [ ] Update developer setup, run, test, and deployment documentation as each priority lands.

## Release record

- Public launch date: _not set_
- Launch version: _not set_
- Known limitations at launch: _not set_
