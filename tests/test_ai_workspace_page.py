import ast
from pathlib import Path


PAGE_PATH = Path("pages/04_ai_workspace.py")


def load_page_source():
    return PAGE_PATH.read_text(encoding="utf-8")


def test_ai_workspace_page_exists_and_compiles():
    source = load_page_source()

    ast.parse(source)


def test_page_uses_workspace_authorization_and_scoped_file_service():
    source = load_page_source()

    assert "get_workspace_for_user(" in source
    assert "list_files_for_workspace(" in source
    assert "session.get(SharedFile" not in source


def test_page_loads_default_skills_and_required_controls():
    source = load_page_source()

    assert "load_default_skill_registry()" in source
    for label in (
        '"Current Workspace"',
        '"Skill"',
        '"Shared Files"',
        '"Current Task"',
        '"Generate"',
        '"Result"',
    ):
        assert label in source


def test_page_does_not_connect_builder_llm_or_environment():
    source = load_page_source()

    assert "WorkspaceContextBuilder" not in source
    assert "LLMService" not in source
    assert "OPENAI_API_KEY" not in source
    assert "dotenv" not in source


def test_generate_rejects_blank_task_and_uses_placeholder():
    source = load_page_source()

    assert "if not user_request.strip():" in source
    assert "Current Task cannot be blank." in source
    assert "AI generation will be connected in the next step." in source


def test_file_ids_are_not_written_to_custom_global_session_state():
    source = load_page_source()

    assert 'session_state["selected_file_ids"]' not in source
    assert "session_state.selected_file_ids" not in source
