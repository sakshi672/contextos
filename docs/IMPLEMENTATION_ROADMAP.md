# Desktop implementation roadmap

## Phase 0 ? audit and architecture

Audit actual code and baseline tests, select a framework, design the auth and migration boundary, and document privacy and evaluation. Status: documentation and source audit completed; database-backed baseline is blocked by an unavailable PostgreSQL service, and Windows prerequisites remain unverified. See `REPOSITORY_AUDIT.md`.

## Phase 1 ? desktop recall

After restoring the test database, implement additive scoped desktop authentication and its tests, then a Tauri 2 tray utility and keyboard-first palette using real account-scoped search. Support source preview, explicit copy/open, configurable shortcuts, visible conflict and connection/auth states, and quit/hide behavior. Test live API integration and manually verify Windows tray, shortcut, focus, multi-monitor and DPI. Do not expose capture controls or simulated integrations. Do not change or destroy existing user data.

## Subsequent phases ? planned only

2. Explicit desktop capture, permitted active context and exclusions.
3. Task-aware context compiler, preview and approved clipboard transfer.
4. Decisions, corrections, scopes and temporal versioning.
5. Explicit work-session snapshots and supported restoration.
6. Optional context intelligence and typed graph improvements.
7. Scoped integrations, installer, updates and production operations.

Each phase needs additive migrations, security review, tests, documented limitations and a completion report. No performance or competitive claims without measurements.
