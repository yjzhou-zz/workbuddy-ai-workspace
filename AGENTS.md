# Repository Guidelines

## Scope and Architecture

Deliver a lightweight Team AI Workspace MVP in one week using Python 3.10, Streamlit, SQLite, SQLAlchemy, PyMuPDF, an OpenAI-compatible API, and local storage. Do not introduce React, FastAPI, PostgreSQL, Redis, Celery, Docker, LangGraph, vector databases, multi-agent workflows, real registration, or complex permissions in week one.

Keep `app.py` as the Streamlit entry point. Put views in `pages/`, persistence and services in `src/`, and tests in `tests/`. Store files beneath `storage/workspaces/<workspace_id>/` and SQLite at `storage/team_workspace.db`. Every database query, write, and file path must explicitly scope by `workspace_id`.

## Environment and Commands

```powershell
conda activate team_workspace
python --version
streamlit run app.py
python -m pytest
```

Python must report 3.10. Obtain approval before adding dependencies, and update the dependency manifest afterward. At each phase boundary, start the app and perform that phase's acceptance checks.

## Coding and Testing

Follow PEP 8, four-space indentation, and UTF-8. Use `snake_case` for modules, functions, and variables, `PascalCase` for classes, and `UPPER_SNAKE_CASE` for constants. Prefer small, direct implementations over premature abstraction. Add concise Chinese comments at important business boundaries. Keep UI, database access, file parsing, and API calls separated.

Name tests `tests/test_<module>.py` and functions `test_<behavior>()`. Prioritize workspace isolation, safe paths, parsing, and AI context assembly. Implement one small feature at a time. When errors occur, explain the cause before making the smallest fix. Never delete or overwrite existing files without confirmation.

## Security and Reviews

Read API keys only from environment variables such as `OPENAI_API_KEY`; never persist them in source, SQLite, logs, or config. Use imperative commits such as `feat: add workspace selector`. PRs must state scope and verification steps, link issues, include screenshots for UI changes, and call out database or configuration changes.
