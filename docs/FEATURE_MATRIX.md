# Feature matrix

Status indicates evidence in repository, not a blanket guarantee of correctness. PostgreSQL integration was unavailable during this audit.

| Capability | Status | Evidence / limitation |
|---|---|---|
| Web memory library and authentication | Implemented, database verification pending | `src/App.tsx`, `backend/contextos/auth.py`, `memories.py` |
| Browser tab capture | Implemented, manual verification pending | `extension/`, `captures.py` |
| URLs, notes, PDFs, documents, images, OCR | Implemented paths, verification pending | upload and extraction modules; worker required |
| Keyword search and filters | Implemented, database verification pending | `backend/contextos/search.py` |
| Semantic/hybrid search, assistant and suggestions | Partially implemented / verification pending | `ai_search.py`, `ai_assistant.py`, `ai_suggestions.py`; opt-in/provider and evaluation required |
| Projects, tags, collections, graph, timeline, annotations | Implemented paths, database and UI verification pending | `organization.py`, `exploration.py` |
| Import, export and deletion | Implemented paths, verification pending | `imports.py`, `exports.py`, `memories.py` |
| Desktop overlay, tray, shortcuts, desktop auth | Planned | No desktop shell found |
| Desktop capture and active context | Planned | Extension is not universal desktop capture |
| Context compiler and approved injection | Planned | No compiler found |
| Structured decisions, corrections and session restoration | Planned | Not established by existing graph or notes |
| Scoped external API/MCP | Planned | Existing `/v1` API is an internal application API, not an external developer integration |
