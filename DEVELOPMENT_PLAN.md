# Team AI Workspace MVP Development Plan

## Baseline and Technical Constraints

The project delivers a lightweight Team AI Workspace MVP with Python 3.10, Streamlit, SQLite, SQLAlchemy, PyMuPDF, an OpenAI-compatible API, and local storage. Keep `app.py` as the Streamlit entry point, views in `pages/`, small service and persistence modules in `src/`, and tests in `tests/`.

The current product is a **context-aware collaborative LLM application** with a lightweight Agent Harness context layer.

Do not introduce React, FastAPI, PostgreSQL, Redis, Celery, Docker, LangGraph, vector databases, multi-agent workflows, real registration, or complex permissions during the MVP. Do not create `repositories.py`; continue using small, direct service-layer modules.

Store SQLite at `storage/team_workspace.db` and files beneath `storage/workspaces/<workspace_id>/`. Every database query, write, and file path must explicitly scope by `workspace_id`. Read API keys only from environment variables such as `OPENAI_API_KEY`; never persist them in source, SQLite, logs, or configuration.

```text
app.py
pages/
  01_workspaces.py           # Workspace and member management
  02_files.py                # Shared file upload and list UI (Phase 2C)
src/
  db.py                      # connection and initialization
  models.py                  # SQLAlchemy models
  workspace_service.py       # Workspace and membership operations
  file_service.py            # Shared-file metadata and storage operations
  ai_service.py              # context assembly and API calls
storage/
  team_workspace.db
  workspaces/<workspace_id>/{files,outputs}/
tests/
config/                      # non-secret configuration
artifacts/                   # acceptance evidence
requirements.txt
```

## Phase 1: Workspace and Member Management

**Status: Complete.**

- Create and select a Workspace.
- Switch between preset demo users.
- Isolate Workspace data by membership and `workspace_id`.
- Display the Workspace member list.
- Allow an Owner to add a Member.
- **Primary page:** `pages/01_workspaces.py`.
- **Acceptance:** Data survives restart; the current user and Workspace selections are visible; non-members cannot access a Workspace; only Owners can add Members; member lists remain isolated between Workspaces.

## Phase 2: Shared Files

**Status: Complete.**

**Completed scope:**

- Persist `SharedFile` metadata and store files in isolated `storage/workspaces/<workspace_id>/files/` directories.
- Upload PDF, TXT, and Markdown files; list Workspace files with uploader, upload time, and file size; download files safely.
- Allow only Workspace Owners to delete files, with a confirmation step before deletion.
- Isolate file listing, reads, parsing, and deletion by `workspace_id`; cross-Workspace `file_id` access cannot read, parse, or delete a file.
- Parse PDF bytes into ordered pages and authorize Workspace PDF reads and parsing through the service layer.

**Permissions:**

- Owners can upload, view, download, and delete files.
- Members can upload, view, and download files, but cannot delete them.
- Non-members cannot access Workspace files.
- Page-level controls improve the user experience, while service-layer operations independently revalidate membership and Owner permission.

**MVP parsing scope:**

- Only PDF content is parsed during the MVP.
- TXT and Markdown retain upload, listing, download, and Owner deletion; their content parsing is deferred until after the MVP.
- The first Workspace Context and RAG implementation uses only parsed PDF text. TXT and Markdown parsing is not complete.

**Acceptance results:**

- Automated: document parser `29 passed`; document service `11 passed`; file service `75 passed`; storage service `75 passed`; full suite `226 passed`; `compileall` passed.
- Manual Shared Files page acceptance passed: Owner upload, listing, download, and confirmed deletion; Member upload and download; no deletion control for Members; Workspace file-list isolation; pending deletion state does not carry across Workspace switches.

**Known limitations:**

- Parsing supports ordinary text PDFs only; OCR, scanned-document text recognition, images, and table structure extraction are not supported.
- Password-protected PDFs cannot be decrypted.
- TXT and Markdown do not enter Workspace Context or RAG.
- Deletion is permanent with no recycle bin; bulk deletion and background orphan-file cleanup are not available.

### Phase 2A: SharedFile Metadata Model and Service

- Add a `SharedFile` SQLAlchemy metadata model scoped by `workspace_id`.
- Add small service-layer functions for metadata creation, listing, lookup, and validation with explicit Workspace membership checks.
- Add tests for metadata persistence, Workspace isolation, membership access, and required validation.
- **Files:** `src/models.py`, `src/file_service.py`, and file-service tests.
- **Not included in Phase 2A:**
  - Real file saving.
  - TXT, Markdown, or PDF parsing.
  - A Streamlit upload page.
  - RAG, embeddings, or a vector database.
- **Acceptance:** Metadata persists; every operation is explicitly scoped by `workspace_id`; members can access only their Workspace metadata; cross-Workspace access fails; existing Phase 1 behavior remains intact.

### Phase 2B: Secure Physical File Storage

- Save supported files beneath `storage/workspaces/<workspace_id>/files/`.
- Sanitize names, prevent absolute paths and traversal, and keep every resolved path inside the selected Workspace.
- Parse PDF text by page with PyMuPDF. TXT and Markdown retain shared-file upload, listing, download, and Owner deletion only; their content parsing is deferred until after the MVP.
- **Acceptance:** Supported files are stored safely; PDF text is parsed through Workspace-authorized reads; TXT and Markdown remain file-management-only formats; unsupported formats return a clear error; cross-Workspace reads and unsafe paths fail.

### Phase 2C: File Upload and Shared List Page

- Create `pages/02_files.py`.
- Upload supported files for the selected Workspace.
- Display Workspace-shared metadata, uploader, upload time, and file size.
- Require a valid current user and Workspace membership before all operations.
- **Acceptance:** Members of the same Workspace see the same file list; different Workspaces cannot see one another's files; upload errors are clear.

### Phase 2D: File Download and Deletion

- Download a shared file only through a Workspace-scoped lookup.
- Delete both metadata and physical files with safe, consistent error handling.
- Define member permissions directly and keep them lightweight.
- **Acceptance:** Download and deletion stay inside the current Workspace; missing files and partial failures are reported clearly; other Workspace files cannot be read or deleted.

## Phase 3: Shared System Prompt

**Status: Complete.**

**Completed scope:**

- Persist `WorkspaceSystemPrompt` with a one-to-one `Workspace.system_prompt` relationship; `workspace_id` is the primary key, so each Workspace has at most one shared Prompt.
- Record `created_at`, `updated_at`, and `updated_by_user_id`; updates preserve creation time and identify the latest editor.
- Provide Workspace-scoped `get_workspace_system_prompt()`, `set_workspace_system_prompt()`, and `clear_workspace_system_prompt()` services.
- Enforce a maximum normalized Prompt length of 20,000 characters.
- Keep all reads and writes isolated by `workspace_id`; non-members cannot access another Workspace's Prompt.

**Permissions:**

- Owners can view, create, update, and clear the shared System Prompt.
- Members can view the same shared Prompt but cannot modify or clear it.
- Non-members are rejected. Service-layer operations revalidate the current User, Workspace, Membership, and Owner role instead of trusting page state.

**System Prompt page:**

- `pages/03_system_prompt.py` provides shared read-only display for Owners and Members.
- Owners receive editing and save controls plus a separate, irreversible-clear confirmation flow; Members receive no write controls.
- Editor and pending-clear state are scoped to the current Workspace ID and are cleared or separated when the Workspace changes.

**Acceptance results:**

- Automated: full suite `263 passed`; `compileall` passed.
- Manual System Prompt acceptance passed, including Owner create/edit/confirmed clear, Member read-only behavior, and Workspace state isolation.
- Phase 3 does not call an LLM. Phase 4 will consume the shared Prompt for AI Chat, but that integration is outside Phase 3.

## Phase 4: AI Chat and File Retrieval

**Status: Complete.**

**Completed functionality:**

- OpenAI-compatible LLM Service with safe environment-variable configuration.
- Filesystem-based Skill Registry with three instruction-only Skills.
- `WorkspaceContextBuilder` for deterministic system and user message assembly.
- Workspace shared System Prompt injection.
- User-selected Workspace file context.
- PDF, UTF-8 TXT, and UTF-8 Markdown text extraction.
- AI Workspace page with Skill selection, shared-file selection, task input, generation, result display, spinner state, and friendly error handling.
- Owner and Member access, validated through the service layer rather than trusting role data in page state.
- Explicit Workspace scoping and isolation for prompts, files, and generated message context.
- Safe failures that do not expose API keys, complete configuration, storage paths, or internal tracebacks.

**Explicitly not implemented:**

- Chat History.
- Conversation Memory.
- RAG or a Vector Database.
- Tool Calling.
- Agent Loop.
- Streaming Output.

**Acceptance results:**

- Automated: full suite `426 passed`.
- `compileall` passed.
- Owner manual acceptance passed.
- Member manual acceptance passed.
- Workspace isolation acceptance passed.
- Real LLM generation acceptance passed.

## Phase 5: Shared Skills

- Persist Workspace-scoped skill names, descriptions, and enabled state.
- Add, enable, and disable shared Skills through lightweight controls.
- Include enabled Skills in AI context assembly.
- **Acceptance:** Members share configuration; Workspaces remain isolated; enabled state survives refresh and restart.

## Phase 6: Activity Log and Generated Results

- Record important Workspace actions with time, member, action, and `workspace_id`.
- Save selected AI responses as generated results in the database and beneath the Workspace's local output directory.
- Provide Workspace-scoped activity and result views.
- **Acceptance:** The create, upload, configure, ask, and save flow works end to end; results survive restart; activity and results remain isolated between Workspaces.

## Testing Discipline and Phase Gates

- Use Python 3.10 and the existing `team_workspace` environment.
- Obtain approval before adding dependencies and update `requirements.txt` afterward.
- Follow PEP 8, four-space indentation, UTF-8, and the existing naming rules.
- Keep UI, database access, file parsing, and API calls separated while preferring small direct services over premature abstraction.
- Name tests `tests/test_<module>.py` and functions `test_<behavior>()`.
- Prioritize Workspace isolation, safe paths, parsing, and AI context assembly.
- Implement one small feature at a time. When an error occurs, explain the cause before applying the smallest fix.
- Never delete or overwrite existing files without confirmation.
- At each phase or subphase boundary, activate the target environment, confirm `python --version` reports Python 3.10, run the relevant tests, start the Streamlit app, and perform that phase's acceptance checks.
- Record UI acceptance evidence when required, and call out database or configuration changes in reviews.

## Recommended Delivery Order

Complete Phase 2 in the order 2A, 2B, 2C, and 2D. Continue with the shared System Prompt, AI Chat and file retrieval, shared Skills, and finally the Activity Log and generated results. Do not start a later phase until the current phase's tests and acceptance gate pass.
