import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.context_budget import BudgetViolation, ContextBudgetReport
from src.skill_prompt_compiler import CompiledSkillPrompt
from src.workspace_context_builder import WorkspaceContextBudgetExceededError


PAGE_PATH = Path("pages/04_ai_workspace.py")


def load_page_source():
    return PAGE_PATH.read_text(encoding="utf-8")


def load_page_function(name, remove_defaults=False):
    tree = ast.parse(load_page_source())
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == name
    )
    if remove_defaults:
        function.args.defaults = []
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {}
    exec(compile(module, str(PAGE_PATH), "exec"), namespace)
    return namespace[name]


def load_generate_function():
    return load_page_function("generate_ai_response", remove_defaults=True)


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
    assert "builder.build_with_diagnostics(" in source
    assert "builder.build_messages(" not in source
    assert "llm_service.generate_text(result.messages)" in source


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
    assert "WorkspaceContextBudgetExceededError" in source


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
    fake_messages = ({"role": "user", "content": "Task"},)
    fake_result = SimpleNamespace(messages=fake_messages)

    class FakeBuilder:
        def __init__(self, registry):
            assert registry is fake_registry

        def build_with_diagnostics(self, **kwargs):
            builder_calls.append(kwargs)
            return fake_result

    class FakeLLMService:
        def __init__(self, config):
            assert config is fake_config

        def generate_text(self, messages):
            llm_calls.append(messages)
            return "Fake answer"

    answer, result = generate(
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

    assert answer == "Fake answer"
    assert result is fake_result
    assert builder_calls == [{
        "session": "fake-session",
        "workspace_id": 11,
        "actor_user_id": 22,
        "skill_name": "document-summary",
        "selected_file_ids": [7, 3],
        "user_request": "Summarize.",
    }]
    assert llm_calls == [fake_messages]


def make_diagnostics():
    compiled = CompiledSkillPrompt(
        name="example-skill",
        instruction="SAFE-INSTRUCTION-NOT-FORMATTED",
        included_sections=("Purpose", "Workflow"),
        original_tokens=100,
        compiled_tokens=40,
    )
    report = ContextBudgetReport(
        workspace_prompt_tokens=10,
        skill_tokens=40,
        file_tokens=30,
        user_request_tokens=5,
        total_input_tokens=101,
        max_input_tokens=200,
        reserved_output_tokens=20,
        max_context_tokens=220,
        remaining_input_tokens=99,
        violations=(),
    )
    return compiled, report


def test_safe_diagnostics_include_counts_ratios_and_sections_only():
    formatter = load_page_function("format_context_diagnostics")
    compiled, report = make_diagnostics()

    values = formatter(compiled, report)

    assert values == {
        "estimated_input": "101 / 200",
        "remaining_input": "99",
        "reserved_output": "20",
        "workspace_prompt": "10",
        "compiled_skill": "40",
        "selected_files": "30",
        "user_request": "5",
        "original_skill": "100",
        "runtime_skill": "40",
        "saved_tokens": "60",
        "runtime_ratio": "40.0%",
        "saved_percentage": "60.0%",
        "included_sections": "Purpose, Workflow",
    }
    rendered = "\n".join(values.values())
    assert compiled.instruction not in rendered
    assert "Workspace secret" not in rendered
    assert "File body" not in rendered
    assert "User request" not in rendered


def test_budget_violation_formatter_is_safe_and_preserves_values():
    formatter = load_page_function("format_budget_violation")

    assert formatter(BudgetViolation("files", 10200, 9000)) == (
        "Files: 10200 / 9000 tokens"
    )
    assert formatter(BudgetViolation("total_input", 14600, 13952)) == (
        "Total input: 14600 / 13952 tokens"
    )


def test_budget_exceeded_stops_before_llm_construction():
    generate = load_generate_function()
    report = ContextBudgetReport(
        workspace_prompt_tokens=1,
        skill_tokens=2,
        file_tokens=100,
        user_request_tokens=3,
        total_input_tokens=120,
        max_input_tokens=100,
        reserved_output_tokens=20,
        max_context_tokens=120,
        remaining_input_tokens=-20,
        violations=(BudgetViolation("files", 100, 80),),
    )
    llm_constructions = []

    class OverBudgetBuilder:
        def __init__(self, registry):
            del registry

        def build_with_diagnostics(self, **kwargs):
            del kwargs
            raise WorkspaceContextBudgetExceededError(report)

    class ForbiddenLLM:
        def __init__(self, config):
            llm_constructions.append(config)

    selected_ids = [7, 3]
    with pytest.raises(WorkspaceContextBudgetExceededError) as error_info:
        generate(
            "session",
            1,
            2,
            "skill",
            selected_ids,
            "request",
            lambda: object(),
            OverBudgetBuilder,
            lambda: object(),
            ForbiddenLLM,
        )

    assert error_info.value.report is report
    assert llm_constructions == []
    assert selected_ids == [7, 3]


def test_page_does_not_persist_old_answer_or_diagnostics():
    source = load_page_source()

    assert 'session_state["generated_text"]' not in source
    assert 'session_state["context_result"]' not in source
    assert "truncate" not in source.lower()
