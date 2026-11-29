# Context OS

Context OS is a personal memory system for capturing, connecting, and finding information across sources and projects, including when the user remembers only partial clues. The intended first release is a web app and browser extension with source-preserving capture, project memory, an explainable knowledge graph, hybrid retrieval, and a source-grounded assistant. The current implementation is a **local development slice**: a light-theme library with account sign-in, private uploads, import/export, explicit browser capture, project exploration, and optional Intelligent Memory code. Cloud AI is off by default and has not been evaluated with a live API key. The complete product scope and sequence are in [ROADMAP.md](ROADMAP.md) and [IMPLEMENTATION_CHECKLIST.md](IMPLEMENTATION_CHECKLIST.md).

## Planned first release

Release 1 combines a responsive web app and Chrome/Chromium extension with:

- One-click browser capture, links, notes, PDFs, supported documents, and images; extracted text, OCR, and source information where available.
- A searchable library with keyword and semantic retrieval, filters, match explanations, and recovery from partial clues.
- Projects, tags, collections, annotations, a saved-memory timeline, and an explainable graph with user-controlled connections.
- Related-memory and project suggestions, plus an optional AI assistant that summarizes, compares, and answers with sources and clearly identified uncertainty.
- Import and export, deletion controls, and transparent, user-controlled AI processing.

The goal is a useful competitive experience across these features; no single feature guarantees an advantage. Desktop and mobile capture, selected activity history, public API/MCP access, and optional sync are later platform work. Product-market validation is not a prerequisite for implementing the planned first-release features.

Phase 0 decisions are in the [product and architecture specification](docs/PHASE_0_SPEC.md). The [interactive design prototype](design/prototype.html) shows Search, Library, Memory detail, and extension save feedback with sample data. Open it directly in a browser; it is a design study, separate from the running app. The [visual system](design/BRAND.md) uses a light theme as the working implementation baseline.

## Run locally

The active web app uses the FastAPI/PostgreSQL backend. Follow [backend setup](backend/README.md) to start PostgreSQL, apply migrations, and run the API and worker; then run `npm.cmd install` and `npm.cmd run dev` (or `npm install` and `npm run dev` on other systems), and open `http://127.0.0.1:5173/`. The development UI proxies `/v1` to port 8766. Do not rerun database initialization against an existing data volume.

The older `python -m server.app` and `data/context.db` belong to the retained SQLite prototype; they do not serve the current `/v1` web app. Preserve existing databases and snapshots.

## Verify

- Backend tests: `.venv\Scripts\python -m unittest discover -s tests -v` (the PostgreSQL integration class needs a running configured database).
- Frontend type check and production build: `npm.cmd run build` (or `npm run build`).

See the [repository audit](docs/REPOSITORY_AUDIT.md) for current verification limits and the [desktop roadmap](docs/IMPLEMENTATION_ROADMAP.md) for the new product direction.

## Current limits

Phase 3 supports pasted-text snippets, manual webpage capture, image uploads, PDFs, and DOCX files. Use **Save webpage** to fetch readable text from a public HTTP(S) URL, including available title, author, publication date, and image link. The app shows when only the URL could be saved; it does not archive the full HTML page. **Save pasted text** stores up to 2 MiB of editable, searchable text with a separate note. **Upload image** accepts PNG, JPEG, or WebP originals up to 20 MiB and runs OCR. **Upload PDF** accepts files up to 50 MiB and 200 pages; a worker extracts selectable text and OCRs up to 40 image-only pages, with page references. **Upload DOCX** accepts files up to 25 MiB and extracts paragraph and table text. Files with no detected text show a partial status. Use **Reprocess original** or **Refresh page text** to retry processing while retaining saved originals, user notes, and previous extracted text. These source types are included in account export/import.

Account ZIP exports now include relationships and annotations. Import maps them to the restored memories and saved text, reports any context it could not restore, and accepts older version 1 and 2 archives. The format does not yet include derived AI suggestions or approved named-entity assignments.

Phase 6 adds optional Intelligent Memory. Without an API key, the settings screen shows AI as unavailable and all core features continue to work. A future local test can put `CONTEXT_OS_OPENAI_API_KEY=...` in the ignored `backend/.env`, then restart both API and worker. Enabling AI for an account requires an explicit cloud-processing checkbox and a monthly token ceiling. Enabled accounts get retryable embeddings, hybrid search with soft date/source/type clues, cited project/memory answers, and reviewable similarity, typed relationship, and named-entity suggestions. The web app shows quoted evidence and lets users remove approved links or entity assignments. Model output is cached against source text and invalidated when that text changes. The local tests mock provider calls; live retrieval quality, cost, and model behavior remain unverified. See [Phase 6 notes](docs/PHASE_6_AI.md).

**Save a link** still stores only user-entered metadata; **Save webpage** fetches public page text. The extension can save visible page text after an explicit click, with metadata-only fallback when access is restricted. Uploads support TXT, Markdown, DOCX, PDF, PNG, JPEG, and WebP. Keyword search covers titles, notes, source details, and active extracted text, with account-scoped filters and an explicitly labeled partial-word fallback. The web app supports multiple projects, tags, and collections per memory, and ZIP exports preserve these assignments. Hosted email verification, abuse controls, browser compatibility checks, live AI evaluation, and release security checks are outstanding. The first public release is planned after the competitive feature set and release-readiness work described in the checklist are complete.

For everyday tasks, see the [user guide](docs/USER_GUIDE.md).
