# Context OS: project master document

| | |
| --- | --- |
| Last updated | **16 December 2026** |
| Code state described | branch `vision_alignment`, commit `d4afefe` (3 December 2026), pushed to `origin` |
| Current milestone | **M1: Foundation + vision alignment complete; awaiting merge and real-model validation** |
| Repository | `github.com/sakshi672/contextos` (private); local copy `C:\Users\Sakshi Gupta\contextOS` |
| Architecture | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Full vision | [docs/PRODUCT_VISION.md](docs/PRODUCT_VISION.md) (74 sections; the long-term specification) |

This is the single source of truth for status, history and the plan. Where another document disagrees with this one, this one wins (see §11 for which documents are superseded). Facts marked **(unverified)** could not be checked against code or test output during the 16 December audit.

---

## 1. Project vision

**Problem.** Knowledge work is scattered across apps, tabs, documents and AI chats. People forget where they saw things, lose context when switching tasks, re-explain the same background to every AI tool, forget why decisions were made, and let outdated information keep influencing them. Existing tools each solve a slice (notes, bookmarks, search, chat).

**Vision.** Context OS is a user-owned personal context layer: it remembers what you saved, decided and corrected, understands what you are working on, and delivers current, source-backed context wherever you are, including into other AI tools, through one global shortcut. Tagline: *Your context. Everywhere.* Promise: *Remember anything. Recall anywhere. Continue everything.*

**Target audience (initial).** Knowledge workers with heavy context fragmentation: heavy AI users, founders, software developers, researchers, product managers, designers, content creators. Broader consumer and team markets only after retention is validated.

**USP.** Not any single feature but the combination of five capabilities into one lifecycle (Capture → Understand → Organize → Remember → Retrieve → Compile → Transfer → Learn → Update):
1. Universal accessibility (global shortcut from any desktop app).
2. Situational intelligence (understands the current task).
3. Evolving memory (decisions, corrections, preferences, supersession, not just documents).
4. Context compilation (turns fragments into a current, cited, task-ready packet).
5. Context portability (carry context into any AI tool or agent, e.g. via MCP).

The vision itself says these claims must still be validated against competitors and real users.

**Final intended capabilities** (detail in PRODUCT_VISION.md §7–55): native desktop utility with palette and sidebar; capture of web, documents, images, audio/video, communications; multi-layered memory (semantic, episodic, working, decision, correction, preference, procedural, prospective, relationship, temporal); context-aware recall from the active app; the Context Compiler and context injection; a personal context passport; work-session continuity and Resume; a living knowledge graph; proactive rediscovery, contradiction and knowledge-gap detection; a source-grounded assistant; MCP, APIs and SDK; optional sync; team memory; a privacy center and full portability.

**Long-term scope** (vision §73): Stage 1 universal personal memory → Stage 2 personal context intelligence → Stage 3 portable AI memory → Stage 4 permission-aware context infrastructure for apps, agents and organisations. Monetisation ideas (Free / Pro / Power / Teams / Developer platform, vision §61) are unvalidated.

---

## 2. Current project status

**Stage.** Private local development. One developer machine (Windows 11), no hosted environment, no users, no public release. Not an MVP yet (see readiness below).

**Branches.** `main` on GitHub has phases 0–7 merged (PR #15, 29 November 2026). All vision-alignment work (35 commits on top of `origin/main`) is on `vision_alignment`, pushed. The user planned to open the PR (base `main`) themselves; whether it has been opened or merged **could not be verified** on 16 December (no GitHub access from the audit session). The local `main` branch is stale (it stops at phase 0); use `origin/main`.

**Verification baseline (last recorded run, 2–3 December 2026).** 79 Python tests passed against local PostgreSQL (37 integration, plus memory model, retrieval, compiler, desktop, sessions, privacy, MCP, AI clues, legacy snapshot). `npm run build` and `desktop:build` passed. The audit counted 79 test functions in `tests/` but did **not** re-run them.

### What is functional (implemented and verified by tests and/or a browser or desktop check)

- Accounts: register, sign in/out, cookie sessions with CSRF, password recovery (local outbox), account deletion that removes every owned row and file.
- Capture: notes, pasted text, links, safe public-URL fetch, TXT/MD, DOCX, PDF (page-aware, OCR for up to 40 scanned pages), PNG/JPEG/WebP with OCR; durable extraction jobs with retry and reprocessing.
- Library, keyword search with filters and match reasons, projects, tags, collections, relationships, graph and list view, timeline, annotations, project overview.
- Typed memory: decisions (with alternatives, history, supersede chain), corrections and preferences (scopes, expiry, enable/disable), questions/assumptions/tasks with open/resolved; temporal status and supersession; trust labels everywhere.
- Scoped access tokens with project restriction, expiry, revocation and a content-free access log; token management UI.
- Context Compiler v1, context packets (edit, reorder, approve, secret scan, redact, Markdown/JSON export).
- Work sessions, checkpoints, Resume (web and desktop).
- Desktop app (Tauri 2): pairing, credential in Windows Credential Manager, `Ctrl+Shift+Space` palette with Recall, Remember, Compile, Resume, checkpoint, private mode, autostart, shortcut-conflict handling, unpair. Builds MSI (4.7 MiB) and NSIS (3.2 MiB) installers (not installed).
- Privacy center; secret redaction before every AI call; optional secret flags on saved memories.
- Read-only MCP server (11 tools).
- Export/import ZIP format **version 6** (imports v1–v6) plus browser-bookmark HTML import.
- Light, dark and system themes in the dashboard and palette.

### Partially implemented (code exists; not validated end to end)

- **All AI features** (embeddings, hybrid search, assistant, suggestions, entity/relationship proposals): tested only with a mocked provider. No real key has ever been configured; `CONTEXT_OS_AI_ANSWER_MODEL` is unset, so answers return 503 even with a key.
- **Browser extension:** code complete, but the manual real-browser QA matrix was never run; still uses the legacy credential.
- **Desktop tray/manual checks:** tray menu clicks, multi-monitor placement, DPI scaling and focus return after `Esc` need a person at the screen.
- **Decision and correction memory (vision §30–31):** storage, UI and compiler use exist; "link a decision to the memories that informed it" and "offer to remember a correction when the user corrects an AI" do not.
- **Interruption recovery:** checkpoints and Resume exist; reopening local files or workspaces does not.
- **MCP:** read tools only; never tried with a real client such as Claude Desktop.
- **Export:** typed memories, packets and sessions are exported; approved entities and AI suggestions are not; no Markdown/JSON export of the whole account.

### Not started

Active context signals; contextual recall from the current app; cross-app capture of selected text, clipboard, screenshots; floating context sidebar (vision §10); palette "Ask" mode; packet insertion into other apps; model-based compression; project state view; AI session summaries; intelligent rediscovery; contradiction detection; knowledge-gap detection; cross-project connections; living graph updates; context passport; public API/SDK; sync; teams; extra capture formats (PPTX, XLSX/CSV, EPUB, audio/video); onboarding; non-English search; S3 object storage; and all release readiness (rate limits, email verification, monitoring, backups, security review, accessibility, performance, end-to-end tests, hosting, store listing).

### Distance from the vision and MVP readiness

Roughly, against the vision's priority order (§69): **Foundation ≈ 85%** (AI unvalidated), **Universal desktop layer ≈ 50%** (palette done; cross-app capture and contextual recall missing), **Core differentiation ≈ 40%** (compiler and typed memory done; active context and injection missing), **Work continuity ≈ 55%**, **Advanced intelligence ≈ 0%**, **Platform expansion ≈ 10%** (read-only MCP), **Release readiness ≈ 15%**. These percentages are the auditor's judgement from the checklist, not measurements.

**MVP readiness: not ready.** A credible private-beta MVP (desktop palette + web app + compiler, used by a few real people) is blocked by: (1) no real-model validation of retrieval, assistant or compiler; (2) no hosted deployment, so nobody else can use it; (3) missing release basics (rate limits, email verification, backups, security review); (4) extension and desktop manual QA.

---

## 3. Technical architecture

Full description: **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** (system diagram, stack, codebase map, data model, flows, security boundaries, configuration, run/build/test commands, decision table). Summary only here:

- **Clients:** React 19/Vite web dashboard (`src/`), Chrome MV3 extension (`extension/`), Tauri 2 desktop palette (`desktop/`), stdio MCP server (`mcp/`).
- **Backend:** FastAPI `/v1` on port 8766 (`backend/contextos/`, 25 routers), a worker for extraction/OCR/embeddings/cleanup, PostgreSQL 17 + pgvector in Docker (compose project `contextos-local`, volume `contextos_pgdata`), originals in `data/uploads/`.
- **Models/algorithms:** PostgreSQL English full text; OpenAI `text-embedding-3-small` (1536-dim) via an adapter; HNSW cosine indexes on memory and passage vectors; reciprocal-rank fusion (k = 60) with currency and confirmation weights (`RankingConfig`, untuned); deterministic Context Compiler with a character/4 token estimate; regex + Luhn secret scanner.
- **Datasets:** only synthetic: `evaluation/seed_cases.json` (6 retrieval cases) and `evaluation/compiler/corpus.json` (17 memories, 2 projects, 3 tasks). No real or consented user corpus exists.
- **Run it:** ARCHITECTURE.md §8. Critical rules: never re-run `local_db init` on an existing machine, never edit or commit `backend/.env`, never delete `data/` or the Postgres volume.

---

## 4. Development and research history

### Timeline

| Date (2026) | Milestone | Branch |
| --- | --- | --- |
| 16 Nov | Phase 0: product/architecture spec, visual identity, light theme chosen, interactive prototype; first prototype (React + stdlib Python + SQLite FTS5) | `phase0_decision_architecture` |
| Nov | Phase 1: FastAPI/PostgreSQL core, accounts, uploads, export/import, deletion | `phase1_core_memory` |
| Nov | Phase 2: MV3 extension one-click capture | `phase2_oneclick` |
| Nov | Phase 3: cross-source capture (URL fetch, PDF, DOCX, images, OCR) | `phase3_crosssource` |
| Nov | Phase 4: search, filters, projects/tags/collections, keyword baseline | `phase4_search_and_organisation` |
| Nov | Phase 5: relationships, graph, timeline, annotations | `phase5_context_exploration` |
| Nov | Phase 6: optional AI (embeddings, hybrid search, cited assistant, suggestions) with mocked provider | `phase6_intelligent_memory` |
| 29 Nov | Phase 7 started (release prep docs); merged to `main` (PR #15). New master vision committed: pivot to a desktop context layer | `phase7_public_release` |
| 2 Dec | Code review against the new vision ([review doc](https://claude.ai/artifact/7bLUTRkGLK6EqrHJNGkTaU)); legacy SQLite code removed; three roadmaps merged into one checklist | `vision_alignment` |
| 2 Dec | Steps 3–9: memory model, retrieval rework, dashboard split + dark mode, Context Compiler v1 + evaluation, desktop pairing + palette, work sessions + Resume, privacy center + redaction + account deletion, read-only MCP. Tests 42 → 79 | `vision_alignment` |
| 2–3 Dec | Rust 1.100.1 + VS 2022 Build Tools installed; desktop app built and run on Windows 11; compiler bug fixed; branch pushed | `vision_alignment` |
| 16 Dec | Documentation audit; this file and the new ARCHITECTURE.md written | (uncommitted) |

The original code for phases 0–7 was written with Codex; the vision-alignment work with Claude.

### Experiments and results

**Keyword retrieval baseline** (`evaluation/keyword_baseline_results.json`, 2 Dec, synthetic, 6 cases): 5/6 found at rank 1, 6/6 within rank 2 (the "article about retries from last month" meaning+date query ranked 2). Query time 61–101 ms. Metadata-only corpus; not a human time-to-find study.

**Hybrid smoke run** (`evaluation/hybrid_smoke_results.json`): same ranks as keyword, 310–395 ms. Uses a fake bag-of-words embedding, so it **proves only that the code path runs**, nothing about semantic quality.

**Context Compiler evaluation** (`evaluation/compiler/README.md`, `results.json`; synthetic, 3 tasks; AMD Family 23 Model 104, 12 logical CPUs, Windows 11, PostgreSQL 17 local):

| Budget | Method | Relevant coverage | Required decisions/corrections | Irrelevant items | Stale unlabelled | Unconfirmed | ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 250 | compiler_keyword | 0.31 | **1.00** | 0 | **0** | **0** | 103 |
| 250 | keyword_topk | **0.90** | 0.56 | 0.33 | 1.33 | 0 | 134 |
| 250 | hybrid_topk | 0.64 | 0.00 | 1.67 | 0 | 0 | 357 |
| 250 | recency_topk | 0.48 | 0.56 | 1.67 | 1 | 1 | 84 |
| 800 | compiler_keyword | 1.00 | 1.00 | 1.33 | 0 | 0 | 105 |
| 800 | compiler_hybrid | 1.00 | 1.00 | 3.00 | 0 | 0 | 124 |
| 800 | keyword_topk | 1.00 | 0.56 | 1.33 | 1.67 | 0.67 | 128 |

Findings: the compiler always kept required decisions/corrections and never leaked stale or unconfirmed items, which every baseline did. **Negative result:** at a tight budget it covers far fewer relevant sources than plain keyword top-k (0.31 vs 0.90), because it spends budget on decisions, corrections and constraints first; this dropped from 0.48 to 0.31 after the 3 Dec fix that made items carry saved text instead of titles. **Negative result:** hybrid compilation pulls in more irrelevant items (3.0 vs 1.33 per task) because vector retrieval has no similarity floor. The broad "any word" keyword fallback also pulls in noise (e.g. "app"). None of this measures real libraries, real embeddings or downstream AI quality; do not cite it as superiority.

### What worked

- Additive migrations on one PostgreSQL store; every new feature landed without touching existing data.
- Building typed memory and temporal status first: compiler, Resume, MCP and trust labels all reuse it.
- One scoped-token model reused by desktop, MCP and API.
- Keeping the desktop token only in Rust; automated checks via WebView2 DevTools and Win32 calls verified it.
- Deterministic, explainable compiler that runs without AI.
- Honest labelling: mocked or unverified features are marked as such in code and docs.

### What failed or was dropped, and lessons

- **SQLite + stdlib Python prototype** replaced by FastAPI/PostgreSQL (it held zero memories; snapshot kept in `data/`). Lesson: prototype data stores need a migration path from day one.
- **Hard-coded answer model `gpt-6.1-terra`** could not be verified and was removed; answers now need an explicit model setting.
- **Assistant sources by recency** (12 most recent) replaced by relevance-based selection.
- **One vector per memory** was weak for long PDFs; replaced by passage embeddings.
- **AI budget month bug** (settlement booked to the wrong month across midnight UTC) fixed.
- **Single 57 KB `App.tsx`** split into routed views.
- **Three conflicting roadmaps** (`ROADMAP.md`, `docs/IMPLEMENTATION_ROADMAP.md`, `docs/FEATURE_MATRIX.md`) merged into one checklist on 2 Dec. This file now sits above that checklist.
- **Desktop toolchain:** the existing 32-bit MinGW (GCC 6.3) could not link a 64-bit Tauri app; VS 2022 Build Tools were required.
- **Compiler title-only items** bug: a saved snippet appeared as only its title; fixed 3 Dec (lowered tight-budget coverage, see above).
- **`tauri dev` race:** the first window load can show a blank palette before Vite is ready; reload fixes it; release builds are unaffected.

### Pivots

1. **Web library → desktop context layer (29 Nov 2026).** The Phase 0 spec put desktop apps, MCP and public API *outside* the first release. The master vision reversed this: a Windows-first desktop utility, the Context Compiler, and portability are now the core. Phase 0's web/extension scope is now "Foundation".
2. **Phase numbering changed.** Branches use phases 0–7 (web product). `docs/EVALUATION_PLAN.md` uses a different scheme (desktop = Phase 1, compiler = Phase 3). The checklist now follows the vision's six priorities instead; treat "phase" numbers in older docs as historical.
3. **Dark mode:** initially explicitly not required (design review, 16 Nov); added because the vision requires it.

---

## 5. Current challenges

**Unresolved problems and known bugs**
- AI has never run against a real provider. Model quality, cost, latency and citation accuracy are unknown.
- Compiler: low relevant coverage at tight budgets; no similarity floor for hybrid retrieval; broad any-word fallback adds noise.
- `RankingConfig` weights are hand-picked and untuned.
- `tauri dev` first-load blank palette (dev only).

**Documentation inconsistencies found in the audit (fix when convenient)**
- `docs/EXPORT_FORMAT.md` documents version 4; the code exports **version 6** (v5 added packets, v6 sessions) and imports v1–v6.
- `backend/README.md` still says export "version 3" and import "versions 1, 2, and 3" in one paragraph.
- `README.md` describes a web-first "local development slice" and puts desktop/MCP in "later platform work"; out of date since the pivot.
- `docs/USER_GUIDE.md` (29 Nov) covers none of the typed memories, compiler, sessions, desktop, privacy center or MCP.
- `IMPLEMENTATION_CHECKLIST.md` leaves "Decision memory" and "Correction memory" unticked under Core differentiation while the same features are ticked under Foundation; and leaves "Tauri desktop tray utility" unticked although the tray exists and only manual clicks remain. Treat these as partial (§6 does).
- `evaluation/compiler/README.md` says baseline rows were unchanged after the 3 Dec fix, but `results.json` baseline latencies differ slightly (e.g. keyword_topk 150 ms vs 134 ms). Quality numbers agree.
- Two migrations share the `0002_` prefix (`0002_manual_url.sql`, `0002_object_deletions.sql`); harmless today but confusing.

**Technical limitations**
- Windows only for desktop; macOS/Linux untested. English-only full-text search. Filesystem object storage only. No visual image matching (image text only after OCR). Token estimates are approximations.

**Research uncertainties and unvalidated assumptions**
- That the combination of features is differentiated enough (vision §5 says this must be validated).
- That users prefer decision/correction-first packets over higher evidence coverage.
- That passage embeddings beat memory-level vectors on real libraries (not measured).
- That a warm palette opens near-instantly (the < 250 ms target is unmeasured).
- That users will keep explicit checkpoints without automatic session capture.
- Pricing and willingness to pay.

**Blockers**
- A real AI provider key and a verified answer model name (cost decision for the owner).
- A person at the Windows screen for tray/DPI/multi-monitor/focus checks.
- A hosting provider and region decision before any staging environment.
- GitHub PR for `vision_alignment` must be opened/merged by the owner.

**Technical debt**
- Extension on legacy `extension_credentials` (migrate to `api_tokens`).
- `Idempotency-Key` only on extension captures.
- Export lacks entities and AI suggestions; no Markdown/JSON account export.
- No CI pipeline; tests need a local PostgreSQL.
- `legacy_export.py` and its test kept only for the SQLite snapshot.
- Extension popup is light-theme only.

---

## 6. Complete development checklist

Legend: `[x]` completed · `[~]` partially completed · `[ ]` not started · `[!]` blocked. Priority: **P0** do next, **P1** needed for MVP, **P2** needed for public launch, **P3** later. Evidence for completed items is in [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md); this list does not repeat it.

### 6.1 Completed milestones

- [x] Phase 0 spec, brand, light theme, prototype, seed retrieval corpus
- [x] FastAPI/PostgreSQL core, accounts, CSRF, recovery, ownership on every route, live DB test suite
- [x] Capture: notes, text, links, URL fetch, TXT/MD, DOCX, PDF + OCR, images + OCR, extension capture
- [x] Library, keyword search + filters, projects/tags/collections, relationships, graph, timeline, annotations
- [x] Export/import (now v6) and permanent deletion with retried file cleanup
- [x] Memory types, decisions/corrections/preferences, temporal status, supersession, extended relationship/entity types
- [x] Scoped tokens + access log + management UI
- [x] Passage embeddings, relevance-based assistant sources, configurable provider, budget month fix (mocked provider)
- [x] Dashboard split into views; dark mode
- [x] Context Compiler v1, packets, secret scan, Markdown/JSON transfer, synthetic evaluation
- [x] Desktop pairing, palette (Recall/Remember/Compile/Resume), Credential Manager, shortcuts, built on Windows
- [x] Work sessions, checkpoints, Resume
- [x] Account deletion, redaction before AI calls, Privacy center
- [x] Read-only MCP server
- [x] User help for core web features (needs update, see 6.2)

### 6.2 Immediate next steps

- [!] **Merge `vision_alignment` into `main`.** P0. Blocked on owner opening the PR at `https://github.com/sakshi672/contextos/compare/main...vision_alignment`. Accept: PR merged; on a fresh pull of `main`, 79 tests pass and both builds pass.
- [ ] **Re-run the baseline** after merge. P0. `unittest discover`, `npm run build`, `npm run desktop:build`, `npm run build:extension`. Accept: all green; record date in §10.
- [ ] **Commit these docs** (PROJECT_MASTER.md, docs/ARCHITECTURE.md). P0. Accept: committed on `main` or the PR branch.
- [ ] **Real-model AI validation** (the main next task; see §7). P0. Depends on a provider key + verified answer model. Files: `backend/.env`, `evaluation/`, `retrieval.py`, `compiler.py`. Accept: §7.
- [~] **Desktop manual checks.** P1. Files: `desktop/README.md` checklist. Accept: tray Open/Pause/Quit, multi-monitor incl. negative coordinates, 100/150/200% DPI, focus returns after `Esc`, `Ctrl+Shift+J` key press all pass on a release build; tick in IMPLEMENTATION_CHECKLIST.
- [ ] **Doc fixes from §5** (export v6 doc, backend README export line, README rewrite to point here, USER_GUIDE update, checklist ticks). P1. Accept: no doc contradicts the code.

### 6.3 Core functionality (to reach the vision's core loop)

- [~] Decision memory: link a decision to the memories that informed it; show "decided because" in detail and packets. P1. Depends: none. Files: `typed_memories.py`, `memory_relationships` (`resulted_in`/`derived_from`), `DecisionsView.tsx`. Accept: a decision lists its source memories; compiler cites them.
- [~] Correction memory capture flow: when the user corrects an AI answer, offer "remember this correction" with scope. P1. Files: `AssistPanel.tsx`, `typed_memories.py`. Accept: one-click correction saved as proposal → confirm → applied by the next compile.
- [ ] Compiler similarity floor and tighter keyword fallback. P1. Depends: real-model evaluation. Files: `compiler.py`, `retrieval.py`. Accept: irrelevant items at 800 tokens ≤ keyword top-k on the eval set without losing required items.
- [ ] Compiler evidence-budget policy (reserve a share of budget for evidence). P1. Accept: tight-budget relevant coverage ≥ 0.6 on the synthetic set with required coverage still 1.0.
- [ ] Per-source explanation of why each passage was chosen. P2. Files: `retrieval.py`, `ai_assistant.py`, `AssistPanel.tsx`.
- [ ] Palette "Ask" mode wired to the assistant. P1. Depends: real-model validation. Files: `desktop/src/Palette.tsx`, `lib.rs`, `/v1/token/` route + `ask` scope decision.
- [ ] Cross-application capture: selected text, clipboard (on demand only), screenshot region, active-window source, with exclusions. P1. Files: `desktop/src-tauri/src/lib.rs`, `/v1/token/captures/*`. Accept: each capture explicit, private mode blocks it, excluded apps blocked.
- [ ] Active context signals (active app, window title, URL, selected project) with per-app exclusions and pause; nothing captured without consent. P1. Depends: cross-app capture. Accept: signals visible to the user, passed as `active_context` to compile.
- [ ] Contextual recall from the palette based on the active app/document. P1. Depends: active context.
- [ ] Packet insertion into the active app/browser with a record of where it was pasted. P2. Depends: active context.
- [ ] Floating context sidebar (vision §10). P2.
- [ ] Project state view (active decisions, open questions, tasks). P2. Files: `exploration.py`, new view.
- [ ] Optional AI session summary (labelled generated). P2. Depends: real-model validation.
- [ ] Reopen local files/folders/workspaces from Resume. P3.
- [ ] Move extension to `api_tokens` (capture scope) and retire `extension_credentials`, without breaking paired extensions. P2.
- [ ] Extension "remember selected text" and read-only recall. P2. Depends: previous item.
- [ ] Export entities and AI suggestions; Markdown/JSON account export. P2. Files: `exports.py`, `imports.py`, `docs/EXPORT_FORMAT.md`.
- [ ] Extra capture formats: PPTX, XLSX/CSV, EPUB, HTML files, audio/video transcripts. P3.
- [ ] First-run onboarding (account, extension, desktop pairing, first capture/search, AI opt-in). P1.
- [ ] Per-account provider/model choice and a local provider adapter. P3.
- [ ] Non-English full-text search (detected language per memory). P3.

### 6.4 Research and experimentation

- [!] Hybrid retrieval vs keyword on vague-memory queries with a real embedding model. P0. Blocked: provider key. Files: `evaluation/keyword_baseline.py --hybrid` (swap fake embedding for real). Accept: results file with real model name, top-1/top-5 and latency; conclusion recorded in §4.
- [!] Passage-level vs memory-level vectors: recall and latency on a representative library. P0. Blocked: key + corpus.
- [!] Compiler eval with real embeddings, plus downstream task quality (ask a real model to do each task with each packet) and user editing effort. P0/P1. Blocked: key.
- [ ] Tune `RankingConfig` against recorded runs; record every change with its run. P1.
- [ ] Build a larger, consented or synthetic-but-realistic corpus (≥ 200 memories, ≥ 30 queries, with gold labels). P0. Files: `evaluation/`. Accept: versioned fixture, no personal data.
- [!] Assistant citation factual-support check with a live model. P1. Blocked: key.
- [ ] Measure warm palette open time (p95) on named hardware. P2.
- [ ] Competitive validation of the USP with 5–10 target users. P1.

### 6.5 Testing and validation

- [~] Desktop manual Windows checks (see 6.2). P1.
- [ ] Real-browser extension QA matrix (`extension/README.md`). P1.
- [ ] MCP check with a real client (Claude Desktop or similar). P1. Files: `mcp/README.md`.
- [ ] End-to-end tests for capture → extraction → search → compile → export/delete. P2.
- [ ] CI that runs unit + integration tests with a PostgreSQL service container. P2.
- [ ] Performance test with a representative library size; document limits. P2.
- [ ] Accessibility review (keyboard, focus, contrast, reduced motion, screen readers, graph alternative). P2.
- [ ] Visual consistency review at desktop and small-screen sizes, dense and empty data. P2.

### 6.6 MVP completion (private beta: a few real users)

Definition: desktop palette + web dashboard + extension, hosted on staging, with validated retrieval and compiler, used daily by 3–5 people for two weeks.
- [ ] All P0 items above done. 
- [ ] MCP write tools as proposals (`add_memory`, `propose_decision`, `propose_correction`, `write_proposals` scope). P1.
- [ ] Staging deployment (choose provider/region; containerised API + worker; managed PostgreSQL; S3-compatible storage adapter; HTTPS). P1.
- [ ] Email verification and rate limits on auth, recovery, uploads, URL fetch, capture, AI. P1.
- [ ] Backups with a tested restore. P1.
- [ ] Signed desktop installer and update path. P1.
- [ ] Onboarding and updated user guide. P1.
- [ ] Beta feedback loop: packet editing rate, recall success, time-to-first-packet (vision §63–65), without collecting content. P1.

### 6.7 Product launch

- [ ] Security review of auth, authz, uploads, URL fetching, extension messaging, desktop credentials, AI data flow. P2.
- [ ] Provider data-retention review and privacy notice; currency cost display; no training on private data without consent. P2.
- [ ] Personal-data detection beyond secrets; optional redaction at capture. P2.
- [ ] Extension store listing, permission descriptions, privacy disclosures. P2.
- [ ] Production hosting, domain, TLS, migration and rollback procedure, staging walkthrough. P2.
- [ ] Pricing experiment (vision §61). P2.
- [ ] Release record filled in (IMPLEMENTATION_CHECKLIST "Release record"). P2.

### 6.8 Production readiness

- [ ] Monitoring and safe error handling that never logs private content. P2.
- [ ] Abuse protection and quotas. P2.
- [ ] Idempotency keys on all writes. P2.
- [ ] Incident, backup-retention and deletion-delay documentation. P2.
- [ ] macOS desktop build (after Windows is stable). P3.

### 6.9 Advanced features and long-term

- [ ] Intelligent rediscovery with controls and reasons. P3.
- [ ] Contradiction detection with quoted evidence and review. P3.
- [ ] Knowledge-gap detection. P3.
- [ ] Cross-project connections with provenance. P3.
- [ ] Living knowledge graph that updates on supersede/correct/resolve. P3.
- [ ] Opt-in model compression in the compiler (budgeted, labelled, cited). P3.
- [ ] Personal context passport with profiles. P3.
- [ ] Public API docs and SDK. P3.
- [ ] Optional end-to-end encrypted sync; mobile capture. P3.
- [ ] Team spaces and organisational memory. P3.
- [ ] Reusable personal workflows and smart context clipboard (vision §43–44). P3.

---

## 7. Immediate next steps

**Exact stopping point.** All nine vision-alignment steps are done and pushed on `vision_alignment` (`d4afefe`, 3 Dec 2026). 79 tests passed at that time. The desktop app builds and runs. No real AI provider has ever been used. Nothing has been worked on since 3 December except this documentation (16 December). The PR to `main` may not exist yet.

**Before anything else (housekeeping, ~1 hour):** open and merge the `vision_alignment` PR, pull `main`, start Docker, run the four checks in 6.2, and commit these two docs.

**The next task: validate retrieval and the compiler with a real model.**
1. Choose a provider budget, verify a current answer model name with the provider, and set `CONTEXT_OS_OPENAI_API_KEY` and `CONTEXT_OS_AI_ANSWER_MODEL` in `backend/.env` (restart API and worker).
2. Build a larger evaluation corpus (≥ 200 memories, ≥ 30 vague queries, gold labels) in `evaluation/`.
3. Add a real-embedding option to `evaluation/keyword_baseline.py --hybrid` and `evaluation/compiler/run_eval.py`.
4. Run keyword vs hybrid vs passage-level; run the compiler at 250/800/3000 tokens; inspect 20 assistant answers for citation support.
5. Add a similarity floor and evidence-budget share to the compiler; re-run; keep both before/after results.
6. Record results and conclusions in §4 and the evaluation READMEs.

**Why this comes next.** Everything differentiating (hybrid recall, the assistant, the compiler, a future palette "Ask" mode, active-context recall) rests on retrieval quality that has only been tested with a fake embedding. The one real finding so far is negative (low coverage at tight budgets, no similarity floor). Building more features on unmeasured retrieval risks rework; hosting a beta with unvalidated AI risks a poor first impression.

**Success looks like.** A committed results file with a real model; hybrid beats keyword on vague queries (or we learn it doesn't and why); compiler keeps required coverage 1.0 with tight-budget relevant coverage ≥ 0.6 and irrelevant items no worse than keyword top-k; ≥ 90% of sampled assistant claims supported by their citations; cost per 1,000 memories embedded recorded.

**Do not start until this is done:** palette Ask mode, active context and contextual recall, AI session summaries, model compression, rediscovery/contradiction/gap detection, public launch work, or any pricing work. Manual desktop checks, extension QA and doc fixes can run in parallel because they do not depend on AI quality.

---

## 8. Final product roadmap

| Milestone | Goal | Contents | Exit criteria |
| --- | --- | --- | --- |
| **M1 Foundation + alignment** (done, pending merge) | Web, extension, desktop palette, compiler, sessions, privacy on one backend | §6.1 | Merged to `main`, 79 tests green |
| **M2 Validated intelligence** | Know retrieval and compiler quality with real models | §7, §6.4 | Results recorded; targets in §7 met or consciously revised |
| **M3 Desktop-first core loop** | Capture and recall from any app | Cross-app capture, active context, contextual recall, palette Ask, decision links, correction capture, manual QA | A user can capture, recall and compile without opening the dashboard |
| **M4 Private beta (MVP)** | Real people use it daily | §6.6: staging, auth hardening, backups, signed installer, onboarding, MCP write proposals, metrics | 3–5 users for 2 weeks; activation and packet-editing metrics collected |
| **M5 Public launch** | Safe to open sign-ups | §6.7, §6.8 | Security review passed, store listing live, launch record filled |
| **M6 Portable AI memory** | Context follows the user into any AI tool | Packet insertion, context passport, API/SDK, extension recall | Packets used in ≥ 2 external AI tools per active user |
| **M7 Proactive intelligence** | The system surfaces what matters | Rediscovery, contradictions, gaps, cross-project links, living graph | Each feature measured against user acceptance rates |
| **M8 Context infrastructure** | Platform for agents and teams | Sync, mobile, teams, organisational memory, developer platform | Vision Stage 4 |

---

## 9. Project resume prompt

Copy this into any AI coding assistant together with this file and the repository:

```
You are resuming development of Context OS, a personal context layer (FastAPI + PostgreSQL/pgvector
backend, React/Vite dashboard, Chrome MV3 extension, Tauri 2 Windows desktop palette, stdio MCP server).

Read these first, in order:
1. PROJECT_MASTER.md  – status, history, decisions, checklist, and the exact next task (§7).
2. docs/ARCHITECTURE.md – how the system is built and how to run it.
3. docs/PRODUCT_VISION.md – only the sections relevant to the task you are doing.
4. IMPLEMENTATION_CHECKLIST.md – evidence for completed items.

Rules:
- Start by verifying the baseline: git status, current branch, then run
  `.venv\Scripts\python -m unittest discover -s tests -v` and `npm run build` (Docker PostgreSQL must be running).
  Report the results before changing anything.
- Never run `python -m backend.contextos.local_db init` on this machine, never edit or commit backend/.env,
  never delete data/ or the contextos_pgdata Docker volume. Migrations must be additive.
- Do not present mocked or synthetic results as real. Do not invent results. Mark anything unverified.
- Ask before installing system software, pushing, or opening pull requests.
- Work on the next task in PROJECT_MASTER.md §7 unless I say otherwise. Keep tests green; add tests for new behaviour.
- After each session, update PROJECT_MASTER.md following its §10 instructions.

First, tell me: what the current state is according to the docs, what you verified, any discrepancies,
and your plan for the next task.
```

---

## 10. Documentation maintenance

- **Last updated:** 16 December 2026, by the documentation audit. Baseline last verified: 2–3 December 2026 (79 tests, builds).
- **Current milestone:** M1 complete pending merge; next is M2 (§8).

**After every significant development or research session:**
1. Update the header table (date, commit, milestone).
2. Move finished items in §6 to `[x]` and add evidence to IMPLEMENTATION_CHECKLIST.md (tests, screenshots, results file). Never tick something that was only mocked or not run.
3. Update §2 lists (functional / partial / not started) if anything moved.
4. Add a timeline row in §4; add experiment results (with hardware, date, corpus) and any failed approach with its lesson.
5. Add or close items in §5 (bugs, blockers, debt).
6. Rewrite §7 so it always names one next task, why, success criteria and what not to start.
7. If architecture changed, update docs/ARCHITECTURE.md, not this file.
8. Keep detail in its home: endpoints in backend/README.md, desktop specifics in desktop/README.md, raw numbers in `evaluation/`. Link, don't copy.
9. Commit docs with the code they describe.

---

## 11. Documentation map (audit result, 16 December 2026)

No files were deleted. Recommended actions are for the owner to approve.

| File | Status | Recommendation |
| --- | --- | --- |
| `PROJECT_MASTER.md` | **Master** | Keep updated (§10) |
| `docs/ARCHITECTURE.md` | **Rewritten 16 Dec** (old version described the desktop as unbuilt) | Keep as the architecture reference |
| `docs/PRODUCT_VISION.md` | Current; long-term specification | Keep; do not duplicate here |
| `IMPLEMENTATION_CHECKLIST.md` | Current build record with evidence; a few tick inconsistencies (§5) | Keep as evidence log; §6 here is the plan |
| `backend/README.md` | Current endpoint reference; one stale export-version line | Keep; fix the line |
| `desktop/README.md` | Current; desktop status and manual checklist | Keep |
| `mcp/README.md`, `extension/README.md` | Current component guides | Keep |
| `evaluation/README.md`, `evaluation/compiler/README.md`, `*.json` results | Current raw evidence | Keep as supporting evidence |
| `docs/PHASE_6_AI.md` | Current AI design and data-flow notes | Keep as supporting reference |
| `docs/EXPORT_FORMAT.md` | **Outdated** (documents v4; code is v6) | Keep; update to v6 |
| `docs/PRIVACY_AND_SECURITY.md` | Principles still valid; some "future" items now built | Keep as principles |
| `docs/PHASE_0_SPEC.md` | Historical; launch scope superseded by the vision pivot; schema and limits still accurate | Keep as historical record |
| `docs/REPOSITORY_AUDIT.md` | **Superseded** (29 Nov snapshot, says no desktop exists) | Archive or delete with approval |
| `docs/EVALUATION_PLAN.md` | **Superseded** by §6.4 and the compiler eval README; uses old phase numbers | Archive or delete with approval |
| `docs/USER_GUIDE.md` | Partly outdated (web features up to 29 Nov only) | Keep; extend |
| `README.md` | **Outdated** product description | Keep; shorten and point to this file |
| `design/BRAND.md`, `design/REVIEW.md`, `design/prototype.html` | Historical design record; tokens still used | Keep |
| `data/context.db`, `data/legacy-snapshot.zip` | Legacy data backups | **Never delete** |
| Claude Doc "code review against the product vision" (2 Dec) | Historical; its plan is fully executed | Reference only |
