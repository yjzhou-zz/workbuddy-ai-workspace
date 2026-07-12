import ast
from pathlib import Path


PAGE_PATH = Path("pages/04_ai_workspace.py")


def load_page_source():
    return PAGE_PATH.read_text(encoding="utf-8")


def load_generate_function():
    tree = ast.parse(load_page_source())
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "generate_ai_response"
    )
    function.args.defaults = []
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {}
    exec(compile(module, str(PAGE_PATH), "exec"), namespace)
    return namespace["generate_ai_response"]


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


def test_page_connects_builder_and_llm_without_reading_environment_directly():
    source = load_page_source()

    assert "WorkspaceContextBuilder" in source
    assert "LLMService" in source
    assert "config_loader()" in source
    assert "OPENAI_API_KEY" not in source
    assert "dotenv" not in source


def test_generate_rejects_blank_task_and_builds_expected_call_chain():
    source = load_page_source()

    assert "if not user_request.strip():" in source
    assert "Current Task cannot be blank." in source
    assert "builder.build_messages(" in source
    assert "llm_service.generate_text(messages)" in source


def test_builder_receives_selected_page_values():
    source = load_page_source()

    for argument in (
        "workspace_id=current_workspace_id",
        "actor_user_id=current_user_id",
        "skill_name=selected_skill_name",
        "selected_file_ids=selected_file_ids",
        "user_request=user_request",
    ):
        assert argument in source


def test_page_uses_spinner_and_safe_error_messages():
    source = load_page_source()

    assert 'st.spinner("Generating AI response...")' in source
    assert "traceback" not in source
    assert "api_key" not in source
    assert "WorkspaceContextBuilderError" in source
    assert "LLMConfigError" in source
    assert "LLMRequestError" in source
    assert "LLMResponseError" in source


def test_file_ids_are_not_written_to_custom_global_session_state():
    source = load_page_source()

    assert 'session_state["selected_file_ids"]' not in source
    assert "session_state.selected_file_ids" not in source


def test_generate_function_passes_values_through_fake_services():
    generate = load_generate_function()
    builder_calls = []
    llm_calls = []
    fake_registry = object()
    fake_config = object()
    fake_messages = [{"role": "user", "content": "Task"}]

    class FakeBuilder:
        def __init__(self, registry):
            assert registry is fake_registry

        def build_messages(self, **kwargs):
            builder_calls.append(kwargs)
            return fake_messages

    class FakeLLMService:
        def __init__(self, config):
            assert config is fake_config

        def generate_text(self, messages):
            llm_calls.append(messages)
            return "Fake answer"

    result = generate(
        "fake-session",
        11,
        22,
        "document-summary",
        [7, 3],
        "Summarize.",
        lambda: fake_registry,
        FakeBuilder,
        lambda: fake_config,
        FakeLLMService,
    )

    assert result == "Fake answer"
    assert builder_calls == [{
        "session": "fake-session",
        "workspace_id": 11,
        "actor_user_id": 22,
        "skill_name": "document-summary",
        "selected_file_ids": [7, 3],
        "user_request": "Summarize.",
    }]
    assert llm_calls == [fake_messages]
