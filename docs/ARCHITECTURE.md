# Architecture

## Existing implementation

The active web client is React/TypeScript with Vite, using the FastAPI `/v1` API and PostgreSQL. The backend has account-scoped cookie sessions, CSRF-protected writes, migrations, a worker, source storage, keyword search and optional AI routes. A Manifest V3 browser extension has a separate capture-scoped credential. The original SQLite prototype code has been removed; its database file and read-only snapshot are kept in `data/`. See [backend setup](../backend/README.md) and [repository audit](REPOSITORY_AUDIT.md). Existing local data must be preserved. Product direction is in the [product vision](PRODUCT_VISION.md) and build status in the [implementation checklist](../IMPLEMENTATION_CHECKLIST.md).

## Desktop framework decision

Select **Tauri 2** for the planned Windows-first utility: it reuses the existing React/TypeScript skills and system WebView, while Rust-side commands can isolate native permissions and authenticated network operations. It adds a Rust toolchain and requires WebView2 and Windows build prerequisites, none verified in this environment. Electron would offer a mature JavaScript desktop stack and native integration but bundles Chromium/Node and increases distribution and background resource costs. Exact resource or latency claims require measurement. Validate tray, shortcut, monitor, DPI, focus and credential APIs on Windows before relying on them. Keep platform interfaces independent of the shell.

## Phase 1 boundary and proposed contract

Desktop should use a **separate revocable desktop credential**, not reuse the capture-only extension token or weaken cookie/CSRF checks. A signed-in web user explicitly creates a short-lived, one-use pairing code. Exchange issues a hashed-at-rest, scoped, expiring desktop credential; the shell keeps its secret in Windows Credential Manager through a maintained native credential-store adapter. A native backend client sends the token only to a configured trusted HTTPS origin (loopback HTTP only for local development). Dedicated server routes enforce read-only search and memory-detail scope and account ownership. Revocation, expiration, logout, errors and unauthorized access require tests. The untrusted renderer receives only narrowly typed commands and never receives raw credentials. This is a design, not an implemented contract. An additive migration is expected for desktop pairings/credentials and scopes; final schema and rollback must be reviewed and tested against a disposable database before use.

The overlay should render immediately, show connection/authentication state, and use existing ranked search rather than a mock data store. Tray close hides the window; explicit quit exits. Shortcut registration errors must be visible and settings must not silently replace a working registration. Open-source actions permit only validated HTTP(S) URLs. Copy is user initiated. Do not add background capture. Phase 1 is not complete until a live authenticated search works and Windows behavior is manually checked.

The existing database and data migration approach remain unchanged. No desktop migration should touch or delete legacy SQLite data. Later phases can add capture, context compilation and temporal memory through additive interfaces; they are not implemented in Phase 1.
