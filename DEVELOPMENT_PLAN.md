# Team AI Workspace MVP Development Plan

## Baseline and Recommended Structure

The repository currently contains `app.py`, `config/`, `storage/`, `artifacts/`, and guidance only; it has no dependency manifest, models, or tests. The `team_workspace` environment uses Python 3.10.20 with Streamlit 1.59.1, SQLAlchemy 2.0.51, PyMuPDF 1.28.0, and OpenAI 2.45.0. Pytest is absent. The shell currently uses `base`, so activate `team_workspace` before development. Install nothing in this planning round.

```text
app.py
pages/                       # Streamlit views
src/
  db.py                      # connection and initialization
  models.py                  # SQLAlchemy models
  repositories.py            # workspace-scoped data access
  file_service.py            # storage and TXT/MD/PDF parsing
  ai_service.py              # context assembly and API calls
storage/
  team_workspace.db
  workspaces/<workspace_id>/{files,outputs}/
tests/
config/                      # non-secret configuration
artifacts/                   # acceptance evidence
requirements.txt
```

## Phase 1: Runtime Baseline and Workspaces

- **Input:** Current page, target environment, workspace name.
- **Output:** Create, list, and select workspaces; initialize SQLite.
- **Files:** `app.py`, `src/db.py`, `src/models.py`, `src/repositories.py`, `pages/01_workspaces.py`, `requirements.txt`.
- **Acceptance:** Data survives restart; selection is visible; queries use `workspace_id`; app starts successfully.

## Phase 2: Team Members and Activity Log

- **Input:** Selected workspace, preset members, member-switch actions.
- **Output:** Workspace-specific member selection and activity entries.
- **Files:** `src/models.py`, `src/repositories.py`, `pages/02_team.py`, `pages/06_activity.py`.
- **Acceptance:** Two workspaces cannot see each other's members or logs; entries persist and include time, member, action, and `workspace_id`.

## Phase 3: Shared Files

- **Input:** Selected workspace and TXT, Markdown, or PDF uploads.
- **Output:** Stored file, metadata, preview text, and PyMuPDF PDF extraction.
- **Files:** `src/file_service.py`, `src/models.py`, `src/repositories.py`, `pages/03_files.py`, `storage/workspaces/`.
- **Acceptance:** Members share files; paths stay inside the workspace; unsupported formats show an error; cross-workspace reads fail.

## Phase 4: Shared Prompt and Skills

- **Input:** Workspace, system prompt, skill names and descriptions.
- **Output:** Persisted prompt and add/enable/disable skill controls.
- **Files:** `src/models.py`, `src/repositories.py`, `pages/04_settings.py`.
- **Acceptance:** Members share configuration; workspaces remain isolated; values survive refresh and restart.

## Phase 5: Workspace AI Q&A

- **Input:** Question, member, prompt, enabled skills, parsed files, environment-based API settings.
- **Output:** API response, context-source summary, and request/result record.
- **Files:** `src/ai_service.py`, `src/repositories.py`, `pages/05_chat.py`, `app.py`.
- **Acceptance:** Missing API key gives a clear error and keys never persist; only current-workspace data is used; prompt, skills, and files appear in assembled context.

## Phase 6: Saved Outputs and Demo Closure

- **Input:** AI response, save action, and phases 1-5 data.
- **Output:** Database and local output records, complete activity history, demo instructions.
- **Files:** `src/file_service.py`, `src/repositories.py`, `pages/05_chat.py`, `pages/06_activity.py`, `tests/`, `README.md`.
- **Acceptance:** Create, upload, configure, ask, and save works end to end; results survive restart; two workspaces remain isolated; startup checks and existing tests pass.

## One-Week Schedule and Gates

Target phase 1 on day 1, phases 2-3 on day 2, phase 4 on day 3, phase 5 on days 4-5, phase 6 on day 6, and fixes/demo rehearsal on day 7. Deliver one testable increment at a time. Before each phase, confirm the environment; afterward, run Streamlit and record acceptance results. Explain failures first, then apply the smallest fix. Dependency installation, file deletion, and stack expansion require prior confirmation.
