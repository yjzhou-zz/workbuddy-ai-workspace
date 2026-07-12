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


def load_submit_function():
    submit = load_page_function("submit_chat_turn", remove_defaults=True)
    submit.__globals__.update(
        {
            "build_safe_chat_metadata": load_page_function(
                "build_safe_chat_metadata"
            ),
            "build_blocked_metadata": load_page_function(
                "build_blocked_metadata"
            ),
            "BLOCKED_MESSAGE": "Blocked safely.",
            "FAILED_MESSAGE": "Failed safely.",
        }
    )
    return submit


def test_page_uses_integer_only_conversation_state_and_chat_services():
    source = load_page_source()

    assert 'CONVERSATION_STATE_KEY = "ai_workspace_conversation_id"' in source
    assert "get_workspace_conversation(" in source
    assert "list_conversation_messages(" in source
    assert "session_state[CONVERSATION_STATE_KEY]" in source
    assert "session.add(" not in source
    assert "ChatMessage(" not in source
    assert "Conversation(" not in source


def test_safe_chat_metadata_uses_same_diagnostics_without_content():
    formatter = load_page_function("build_safe_chat_metadata")
    compiled, report = make_diagnostics()
    result = SimpleNamespace(compiled_skill=compiled, budget_report=report)

    metadata = formatter(result, "fake-model", "within_budget")

    assert metadata["model"] == "fake-model"
    assert metadata["input_tokens"] == 101
    assert metadata["skill_saved_tokens"] == 60
    assert metadata["context_status"] == "within_budget"
    serialized = repr(metadata)
    assert compiled.instruction not in serialized
    assert "messages" not in metadata
    assert not {"api_key", "authorization", "file_content"} & metadata.keys()


def test_success_turn_persists_in_strict_order_and_calls_once():
    submit = load_submit_function()
    compiled, report = make_diagnostics()
    context_result = SimpleNamespace(
        messages=({"role": "user", "content": "request"},),
        compiled_skill=compiled,
        budget_report=report,
    )
    events = []
    stored_messages = [SimpleNamespace(role="user"), SimpleNamespace(role="assistant")]

    class FakeBuilder:
        def __init__(self, registry):
            events.append(("builder_init", registry))

        def build_with_diagnostics(self, **kwargs):
            events.append(("build", kwargs))
            return context_result

    class FakeLLM:
        def __init__(self, config):
            events.append(("llm_init", config))

        def generate_text(self, messages):
            events.append(("llm", messages))
            return "answer"

    def create(*args, **kwargs):
        events.append(("create", args, kwargs))
        return SimpleNamespace(id=55)

    def append_user(*args):
        events.append(("user", args))

    def append_assistant(*args, **kwargs):
        events.append(("assistant", args, kwargs))

    def list_messages(*args):
        events.append(("list", args))
        return stored_messages

    config = SimpleNamespace(model="fake-model")
    outcome = submit(
        "session", 1, 2, None, "skill", [9, 7], "request",
        lambda: "registry", FakeBuilder, lambda: config, FakeLLM,
        create, lambda *args: None, append_user, append_assistant,
        list_messages, WorkspaceContextBudgetExceededError,
    )

    event_names = [event[0] for event in events]
    assert event_names == [
        "create", "user", "builder_init", "build", "llm_init", "llm",
        "assistant", "list",
    ]
    assert event_names.count("build") == 1
    assert event_names.count("llm") == 1
    assert outcome["conversation_id"] == 55
    assert outcome["messages"] is stored_messages
    assistant_kwargs = next(
        event[2] for event in events if event[0] == "assistant"
    )
    assert assistant_kwargs["status"] == "success"
    assert assistant_kwargs["metadata"]["input_tokens"] == 101


def test_existing_conversation_is_reused_without_create():
    submit = load_submit_function()
    compiled, report = make_diagnostics()
    result = SimpleNamespace(
        messages=(), compiled_skill=compiled, budget_report=report
    )
    calls = []

    class Builder:
        def __init__(self, registry):
            del registry

        def build_with_diagnostics(self, **kwargs):
            return result

    class LLM:
        def __init__(self, config):
            del config

        def generate_text(self, messages):
            del messages
            return "answer"

    outcome = submit(
        "session", 1, 2, 44, "skill", [], "request",
        lambda: object(), Builder, lambda: object(), LLM,
        lambda *args, **kwargs: pytest.fail("must not create"),
        lambda *args: SimpleNamespace(id=44),
        lambda *args: calls.append("user"),
        lambda *args, **kwargs: calls.append("assistant"),
        lambda *args: [], WorkspaceContextBudgetExceededError,
    )

    assert outcome["conversation_id"] == 44
    assert calls == ["user", "assistant"]


def test_user_save_failure_stops_builder_and_llm():
    submit = load_submit_function()
    calls = []

    class ForbiddenBuilder:
        def __init__(self, registry):
            calls.append(("builder", registry))

    with pytest.raises(RuntimeError, match="user save failed"):
        submit(
            "session", 1, 2, None, "skill", [], "request",
            lambda: object(), ForbiddenBuilder, lambda: object(), object,
            lambda *args, **kwargs: SimpleNamespace(id=1),
            lambda *args: None,
            lambda *args: (_ for _ in ()).throw(
                RuntimeError("user save failed")
            ),
            lambda *args, **kwargs: calls.append("assistant"),
            lambda *args: [], WorkspaceContextBudgetExceededError,
        )

    assert calls == []


def test_blocked_turn_skips_llm_and_saves_blocked_assistant():
    submit = load_submit_function()
    report = ContextBudgetReport(
        workspace_prompt_tokens=1, skill_tokens=2, file_tokens=100,
        user_request_tokens=3, total_input_tokens=120,
        max_input_tokens=100, reserved_output_tokens=20,
        max_context_tokens=120, remaining_input_tokens=-20,
        violations=(BudgetViolation("files", 100, 80),),
    )
    calls = []

    class BlockedBuilder:
        def __init__(self, registry):
            del registry

        def build_with_diagnostics(self, **kwargs):
            del kwargs
            raise WorkspaceContextBudgetExceededError(report)

    outcome = submit(
        "session", 1, 2, None, "skill", [7], "request",
        lambda: object(), BlockedBuilder, lambda: calls.append("config"),
        lambda config: calls.append(("llm", config)),
        lambda *args, **kwargs: SimpleNamespace(id=5), lambda *args: None,
        lambda *args: calls.append("user"),
        lambda *args, **kwargs: calls.append(("assistant", kwargs)),
        lambda *args: [], WorkspaceContextBudgetExceededError,
    )

    assert outcome["status"] == "blocked"
    assert "config" not in calls
    assistant = next(item for item in calls if isinstance(item, tuple))
    assert assistant[1]["status"] == "blocked"
    assert assistant[1]["metadata"]["context_status"] == "blocked"


def test_llm_failure_saves_safe_failed_assistant_once():
    submit = load_submit_function()
    compiled, report = make_diagnostics()
    result = SimpleNamespace(
        messages=(), compiled_skill=compiled, budget_report=report
    )
    assistant_calls = []

    class Builder:
        def __init__(self, registry):
            del registry

        def build_with_diagnostics(self, **kwargs):
            del kwargs
            return result

    class FailingLLM:
        def __init__(self, config):
            del config

        def generate_text(self, messages):
            del messages
            raise RuntimeError("SECRET traceback detail")

    outcome = submit(
        "session", 1, 2, None, "skill", [], "request",
        lambda: object(), Builder, lambda: object(), FailingLLM,
        lambda *args, **kwargs: SimpleNamespace(id=6), lambda *args: None,
        lambda *args: None,
        lambda *args, **kwargs: assistant_calls.append((args, kwargs)),
        lambda *args: [], WorkspaceContextBudgetExceededError,
    )

    assert outcome["status"] == "failed"
    assert len(assistant_calls) == 1
    args, kwargs = assistant_calls[0]
    assert "SECRET" not in args[4]
    assert kwargs == {"status": "failed", "metadata": None}


def test_page_lists_workspace_conversations_without_direct_queries():
    source = load_page_source()

    assert "list_workspace_conversations(" in source
    assert "get_workspace_conversation(" in source
    assert "list_conversation_messages(" in source
    assert "select(Conversation" not in source
    assert "session.query(" not in source
    assert 'session_state["conversation_rows"]' not in source


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Planning", "Planning · #12"),
        ("  Review  ", "Review · #12"),
        (None, "Untitled conversation · #12"),
        ("   ", "Untitled conversation · #12"),
    ],
)
def test_conversation_label_uses_title_or_stable_fallback(title, expected):
    formatter = load_page_function("format_conversation_label")

    assert formatter(12, title) == expected


def test_history_selector_uses_integer_ids_and_dedicated_state_key():
    source = load_page_source()

    assert (
        'CONVERSATION_SELECTOR_KEY = "ai_workspace_conversation_selector"'
        in source
    )
    assert "options=list(conversation_labels)" in source
    assert "format_func=conversation_labels.__getitem__" in source
    assert "key=CONVERSATION_SELECTOR_KEY" in source
    assert "conversation_rows = [" in source
    assert '"id": conversation.id' in source
    assert '"title": conversation.title' in source


def test_new_conversation_callback_clears_page_identifier_keys():
    clear_selection = load_page_function("clear_conversation_selection")

    class FakeState(dict):
        pass

    state = FakeState(
        ai_workspace_conversation_id=10,
        ai_workspace_conversation_selector=10,
        ai_workspace_artifact_source_message_id=99,
        unrelated="keep",
    )
    clear_selection.__globals__.update(
        {
            "st": SimpleNamespace(session_state=state),
            "CONVERSATION_STATE_KEY": "ai_workspace_conversation_id",
            "CONVERSATION_SELECTOR_KEY": "ai_workspace_conversation_selector",
            "ARTIFACT_SOURCE_STATE_KEY": (
                "ai_workspace_artifact_source_message_id"
            ),
        }
    )

    clear_selection()

    assert state == {"unrelated": "keep"}


def test_new_conversation_button_does_not_create_or_generate():
    source = load_page_source()
    button_start = source.index('st.button(\n    "New conversation"')
    button_end = source.index("conversation_labels =", button_start)
    button_block = source[button_start:button_end]

    assert "on_click=clear_conversation_selection" in button_block
    assert "create_conversation(" not in button_block
    assert "build_with_diagnostics(" not in button_block
    assert "generate_text(" not in button_block
    assert "append_user_message(" not in button_block


def test_history_switch_only_reads_and_revalidates_selected_id():
    source = load_page_source()
    switch_start = source.index("if (\n        selected_conversation_id is not None")
    switch_end = source.index("selected_skill_name =", switch_start)
    switch_block = source[switch_start:switch_end]

    assert "get_workspace_conversation(" in switch_block
    assert "list_conversation_messages(" in switch_block
    assert "build_with_diagnostics(" not in switch_block
    assert "generate_text(" not in switch_block
    assert "append_user_message(" not in switch_block
    assert "append_assistant_message(" not in switch_block


def test_invalid_workspace_conversation_state_is_cleared_safely():
    source = load_page_source()

    assert "current_conversation_id not in conversation_ids" in source
    assert "selector_conversation_id not in conversation_ids" in source
    assert "st.session_state.pop(CONVERSATION_STATE_KEY, None)" in source
    assert "st.session_state.pop(CONVERSATION_SELECTOR_KEY, None)" in source


def test_only_success_assistant_messages_offer_artifact_save():
    source = load_page_source()
    render_start = source.index("for message_row in message_rows:")
    render_block = source[render_start:]

    assert "message_id in artifact_source_ids" in render_block
    assert '"Save as Artifact"' in render_block
    assert 'message_row["status"] in {"blocked", "failed"}' in render_block


def test_message_rows_keep_only_safe_scalars_including_integer_id():
    converter = load_page_function("message_rows_from_records")
    message = SimpleNamespace(
        id=17,
        role="assistant",
        content="Saved answer",
        status="success",
    )

    assert converter([message]) == [{
        "id": 17,
        "role": "assistant",
        "content": "Saved answer",
        "status": "success",
    }]


def test_real_chat_message_row_uses_database_id_in_artifact_flow():
    from src.models import ChatMessage

    converter = load_page_function("message_rows_from_records")
    collector = load_page_function("collect_artifact_source_message_ids")
    message = ChatMessage(
        conversation_id=2,
        role="assistant",
        content="Persisted answer",
        status="success",
    )
    message.id = 417

    rows = converter([message])

    assert rows[0]["id"] == message.id == 417
    assert isinstance(rows[0]["id"], int)
    assert collector(rows) == {417}
    assert not any(value is message for value in rows[0].values())


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ({"id": 1, "role": "assistant", "status": "success"}, {1}),
        ({"id": 2, "role": "user", "status": "success"}, set()),
        ({"id": 3, "role": "assistant", "status": "blocked"}, set()),
        ({"id": 4, "role": "assistant", "status": "failed"}, set()),
        ({"role": "assistant", "status": "success"}, set()),
        ({"id": None, "role": "assistant", "status": "success"}, set()),
        ({"id": "5", "role": "assistant", "status": "success"}, set()),
        ({"id": True, "role": "assistant", "status": "success"}, set()),
    ],
)
def test_artifact_source_id_collection_is_defensive(row, expected):
    collector = load_page_function("collect_artifact_source_message_ids")

    assert collector([row]) == expected


def test_pending_artifact_state_stores_only_integer_message_id():
    selector = load_page_function("select_artifact_source")
    state = {}
    selector.__globals__.update({
        "st": SimpleNamespace(session_state=state),
        "ARTIFACT_SOURCE_STATE_KEY": "ai_workspace_artifact_source_message_id",
    })

    selector(23)

    assert state == {"ai_workspace_artifact_source_message_id": 23}
    selector(SimpleNamespace(id=24, content="must not persist"))
    assert state == {}


def test_artifact_form_has_required_fields_types_and_default():
    source = load_page_source()

    assert 'ARTIFACT_SOURCE_STATE_KEY = "ai_workspace_artifact_source_message_id"' in source
    assert 'st.text_input(\n                        "Title"' in source
    assert '"Type",\n                        options=["markdown", "summary", "report", "code"]' in source
    assert "index=0" in source
    assert 'st.form_submit_button("Save")' in source
    assert 'st.form_submit_button("Cancel")' in source


def test_save_helper_passes_only_safe_artifact_service_parameters():
    save = load_page_function("save_message_as_artifact", remove_defaults=True)
    calls = []

    def creator(*args):
        calls.append(args)
        return "artifact"

    result = save(
        "session",
        11,
        22,
        33,
        "Summary title",
        "summary",
        creator,
    )

    assert result == "artifact"
    assert calls == [(
        "session", 11, 22, 33, "Summary title", "summary"
    )]
    parameters = save.__code__.co_varnames[: save.__code__.co_argcount]
    assert "content" not in parameters
    assert "created_by_user_id" not in parameters
    assert "source_conversation_id" not in parameters


def test_cancel_and_success_clear_pending_artifact_id():
    source = load_page_source()

    assert "if cancel_artifact:\n                    clear_artifact_source()" in source
    assert "else:\n                        clear_artifact_source()" in source
    assert "saved_artifact.title" in source


def test_pending_source_is_validated_against_current_success_messages():
    source = load_page_source()

    assert "artifact_source_ids = collect_artifact_source_message_ids(" in source
    assert 'message_row.get("id")' in source
    assert "pending_artifact_message_id not in artifact_source_ids" in source
    assert "st.session_state.pop(ARTIFACT_SOURCE_STATE_KEY, None)" in source


def test_artifact_interactions_do_not_generate_or_append_chat():
    source = load_page_source()
    artifact_start = source.index("pending_artifact_message_id =")
    artifact_block = source[artifact_start:]

    assert "save_message_as_artifact(" in artifact_block
    assert "build_with_diagnostics(" not in artifact_block
    assert "generate_text(" not in artifact_block
    assert "append_user_message(" not in artifact_block
    assert "append_assistant_message(" not in artifact_block
    assert "Artifact(" not in artifact_block


def test_artifact_errors_use_safe_fixed_message():
    source = load_page_source()

    assert "InvalidArtifactInputError" in source
    assert "InvalidArtifactSourceError" in source
    assert "ArtifactNotFoundError" in source
    assert source.count('st.error("The Artifact could not be saved.")') == 3
    assert "traceback" not in source
