# WorkBuddy

**A permission-aware, context-budgeted AI collaboration workspace for teams.**

## Overview

WorkBuddy is a Streamlit MVP for teams that need shared, project-level AI context without mixing data between workspaces. Members collaborate through a common Workspace System Prompt, selected project files, and reusable instruction-only Skills while the service layer revalidates membership for every protected operation.

Before an OpenAI-compatible model is called, WorkBuddy assembles the authorized context, compiles the selected Skill into a shorter runtime prompt, estimates token use, and enforces component and total input limits. Conversations and execution outcomes are persisted in SQLite. Successful assistant responses can be saved as independent AI Artifacts for later review.

This repository is an internship-scale Agent/LLM application project, not a production collaboration platform.

## Key Features

- Workspace membership with Owner and Member roles and service-layer access checks.
- Workspace-scoped shared files and a shared System Prompt.
- PDF, UTF-8 TXT, and Markdown context extraction from user-selected files.
- Progressive filesystem-based Skill loading through a validated Skill Registry.
- Section-aware Skill compilation that keeps runtime sections and excludes long examples.
- Provider-independent heuristic token estimation for mixed English and CJK text.
- Component-level Context Budget checks for the Workspace Prompt, compiled Skill, files, user request, and total input.
- Reserved output-token capacity and a hard input limit before generation.
- LLM calls are blocked when assembled input exceeds the configured budget.
- Persistent Conversations and ChatMessages with `success`, `blocked`, and `failed` execution records.
- Workspace conversation history, switching, and database-backed message restoration.
- Saving successful assistant responses as Workspace Artifacts.
- Artifact source tracking through nullable Conversation and ChatMessage references.
- Artifact content survives deletion of its source conversation or message.
- Explicit Workspace-level isolation for prompts, files, conversations, messages, and Artifacts.

## Architecture

```mermaid
flowchart LR
    REQUEST[User Request] --> PERMISSION[Workspace Permission Check]
    PERMISSION --> CONTEXT[WorkspaceContextBuilder]
    CONTEXT --> ASSEMBLY[Prompt / Skills / Files]
    ASSEMBLY --> BUDGET[Context Budget]
    BUDGET -->|Within budget| LLM[LLMService]
    BUDGET -->|Over budget| BLOCKED[Blocked ChatMessage]
    LLM --> CHAT[Conversation Persistence]
    CHAT --> ARTIFACT[Optional Artifact]
```

[See `docs/ARCHITECTURE.md` for the complete architecture and persistence flows.](docs/ARCHITECTURE.md)

The main responsibilities are separated into small modules:

- **Workspace and Membership** — Workspace creation, member listing, roles, and authorization boundaries.
- **WorkspaceContextBuilder** — assembles the final system and user messages from authorized Workspace data.
- **Skill Loader and Compiler** — validates filesystem Skills and compiles selected Markdown sections into runtime instructions.
- **Context Budget Manager** — evaluates component and total estimated token use before an LLM request.
- **LLM Service** — sends validated messages to an OpenAI-compatible chat endpoint.
- **Chat Service** — creates Conversations and persists ordered user and assistant messages.
- **Artifact Service** — creates Workspace Artifacts from verified successful assistant messages and provides isolated reads.
- **Streamlit Pages** — thin interfaces for Workspaces, files, System Prompt management, AI chat, history, and Artifacts.

## Context Budget Flow

The context sent to a model is not a single uncontrolled string. WorkBuddy accounts for:

```text
Workspace Prompt
+ Compiled Skill Instructions
+ Retrieved File Contents
+ User Request
+ Chat Message Structure Overhead
= Estimated Input Tokens
```

Output tokens are reserved separately from the model context capacity. The remaining capacity becomes a hard maximum input budget. Component limits prevent one source—for example, selected files or a long Skill—from consuming the entire context window.

This matters because an oversized request should fail predictably before it reaches a provider. When any component or the total input exceeds its limit, WorkBuddy records a `blocked` assistant outcome and does not call the LLM. It does not silently drop files, truncate the request, or change file order.

## Conversation and Artifact Flow

```text
Conversation
    → User Message
    → Assistant Message: success / blocked / failed
    → Successful Assistant Message
    → Artifact
```

SQLite is the source of truth for chat history. Streamlit session state stores ordinary integer identifiers only; it does not hold ORM objects, database sessions, or a second copy of message history.

Artifact content is read by the service layer directly from a verified assistant ChatMessage. The page cannot submit arbitrary Artifact content, creator IDs, or source Conversation IDs. Artifacts are independent saved results: deleting a source Conversation or ChatMessage sets the corresponding source reference to `NULL`, while the Artifact and its content remain available.

## Security and Isolation

- Every protected service call rechecks current Workspace membership in the database.
- Resource lookups constrain both `workspace_id` and the resource ID.
- Page-provided IDs, roles, creator fields, and session-state values are treated as untrusted.
- Cross-Workspace Conversation, Message, file, and Artifact IDs do not authorize access.
- ORM objects and database Sessions are never stored in Streamlit session state.
- API keys are loaded from local environment configuration and are not persisted in source or application tables.
- Diagnostic metadata contains safe counts and status values only—not API keys, complete prompts, file bodies, assembled messages, or exception tracebacks.
- File paths are resolved beneath Workspace-scoped storage and protected against traversal.

## Tech Stack

- Python 3.10
- Streamlit 1.59
- SQLAlchemy 2.x
- SQLite
- PyMuPDF
- OpenAI-compatible API client
- PyYAML
- pytest

The MVP does not use LangChain, LangGraph, Redis, Docker, or a vector database.

## Project Structure

```text
WorkBuddy/
├── app.py                         # Streamlit entry point and DB initialization
├── pages/
│   ├── 01_workspaces.py           # User, Workspace, membership, and selection UI
│   ├── 02_files.py                # Shared file upload, download, and deletion
│   ├── 03_system_prompt.py        # Shared Workspace System Prompt UI
│   ├── 04_ai_workspace.py         # AI chat, diagnostics, and conversation history
│   └── 05_artifacts.py            # Workspace Artifact list and detail view
├── src/
│   ├── models.py                  # SQLAlchemy models and relationships
│   ├── db.py                      # Engine, Session factory, and initialization
│   ├── workspace_service.py       # Workspace and membership operations
│   ├── file_service.py            # Workspace-scoped file metadata operations
│   ├── storage_service.py         # Safe local file storage
│   ├── system_prompt_service.py   # Shared Prompt permissions and persistence
│   ├── skill_loader.py            # SKILL.md validation and loading
│   ├── skill_registry.py          # Filesystem Skill discovery and lookup
│   ├── skill_prompt_compiler.py   # Runtime Markdown section compilation
│   ├── token_counter.py           # Provider-independent token estimates
│   ├── context_budget.py          # Component and total context limits
│   ├── workspace_context_builder.py # Authorized message assembly
│   ├── llm_config.py              # Environment-based LLM configuration
│   ├── llm_service.py             # OpenAI-compatible text generation
│   ├── chat_service.py            # Conversation and ChatMessage persistence
│   └── artifact_service.py        # Workspace Artifact creation and reads
├── skills/                        # Three instruction-only Skill packages
├── storage/                       # Ignored SQLite and Workspace file data
├── tests/                         # Offline model, service, isolation, and page tests
├── .env.example                   # Non-secret configuration template
└── requirements.txt
```

## Getting Started

The project targets Windows PowerShell and Python 3.10.

```powershell
conda create -n team_workspace python=3.10 -y
conda activate team_workspace
python -m pip install -r requirements.txt
```

Create a local environment file from the template:

```powershell
Copy-Item .env.example .env
```

Use placeholders or your own OpenAI-compatible provider settings—never commit a real key:

```dotenv
LLM_BASE_URL=https://provider.example/v1
LLM_API_KEY=replace-with-your-api-key
LLM_MODEL=replace-with-model-id
LLM_TIMEOUT_SECONDS=60
```

Start the application:

```powershell
streamlit run app.py
```

On startup, `app.py` creates missing SQLite tables through `Base.metadata.create_all()` and seeds the demo users. Runtime database and uploaded files remain under `storage/` and are ignored by Git.

## Testing

Run the offline test suite and compile checks:

```powershell
python -m pytest -q
python -m compileall src pages tests app.py
```

Current verified status:

- **682 tests passed**
- **`compileall` passed**

Tests use temporary SQLite databases, fake LLM clients, and dependency injection. The automated suite does not require a real model call.

## Demo Workflow

1. Open **Workspaces**, select a demo user, and select or create a Workspace.
2. Open **Shared Files** and upload a PDF, TXT, or Markdown project file.
3. As an Owner, configure the shared **System Prompt**; Members can view it.
4. Open **AI Workspace**, choose a Skill and optional Workspace files, then submit a task.
5. Review the Context Budget and Skill-compression diagnostics shown with the result.
6. Continue the persistent Conversation or switch to an earlier Workspace Conversation.
7. Save a successful assistant response as an Artifact with a title and type.
8. Open **Artifacts** to inspect the saved content and its source references.

## Design Decisions

- **Budget before generation:** token estimates and hard limits make oversized context failures deterministic and prevent unnecessary provider calls.
- **Compiled runtime Skills:** loading complete Skills preserves maintainable instructions, while section-aware compilation avoids injecting examples and planning-only guidance on every request.
- **Separate chat history and Artifacts:** chat records execution history; Artifacts represent user-selected durable outcomes that remain useful independently.
- **Service-layer authorization:** hiding controls is not a security boundary, so every operation revalidates membership and Workspace scope.
- **Identifiers in session state:** integer IDs can be revalidated on every rerun; ORM objects and Sessions can become stale or cross security boundaries.
- **Artifacts survive source deletion:** saved outcomes should remain available even when the originating Conversation is removed, so source foreign keys use `SET NULL`.

## Current Scope

WorkBuddy is an MVP and intentionally does not implement:

- production authentication or real user registration;
- real-time collaborative editing;
- Artifact editing, deletion UI, version control, comments, or approval;
- vector-database RAG or embedding-based retrieval;
- an open-ended autonomous agent loop;
- Tool Calling or streaming model output;
- OCR for scanned PDFs or structured extraction of images and tables;
- a database migration framework.

## Test Status

As of the latest local verification:

```text
682 passed
compileall: passed
```

The test count reflects the repository state at the time this README was written and may increase as the project evolves.
