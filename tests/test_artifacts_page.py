import ast
from pathlib import Path
from types import SimpleNamespace

import pytest


PAGE_PATH = Path("pages/05_artifacts.py")


def load_page_source():
    return PAGE_PATH.read_text(encoding="utf-8")


def load_page_function(name):
    tree = ast.parse(load_page_source())
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == name
    )
    module = ast.Module(body=[function], type_ignores=[])
    namespace = {}
    exec(compile(module, str(PAGE_PATH), "exec"), namespace)
    return namespace[name]


def test_artifacts_page_exists_and_compiles():
    ast.parse(load_page_source())


def test_page_uses_current_ids_workspace_permission_and_artifact_services():
    source = load_page_source()

    assert 'session_state.get("current_user_id")' in source
    assert 'session_state.get("current_workspace_id")' in source
    assert "get_workspace_for_user(" in source
    assert "list_workspace_artifacts(" in source
    assert "get_workspace_artifact(" in source


def test_page_is_read_only_and_does_not_use_ai_or_chat_writes():
    source = load_page_source()

    for forbidden in (
        "WorkspaceContextBuilder",
        "LLMService",
        "build_with_diagnostics",
        "generate_text(",
        "append_user_message",
        "append_assistant_message",
        "create_artifact_from_assistant_message",
        "session.add(",
        "session.commit(",
        "select(Artifact",
    ):
        assert forbidden not in source


def test_artifact_label_contains_title_type_and_stable_id():
    formatter = load_page_function("format_artifact_label")

    assert formatter(12, "HEST Summary", "summary") == (
        "HEST Summary · summary · #12"
    )
    assert formatter(13, "HEST Summary", "summary") != formatter(
        12, "HEST Summary", "summary"
    )


def test_detail_conversion_uses_safe_scalars_and_creator_name():
    converter = load_page_function("artifact_detail_from_record")
    artifact = SimpleNamespace(
        id=3,
        title="Report",
        artifact_type="report",
        content="# Full content",
        creator=SimpleNamespace(display_name="Alice"),
        created_at="created",
        updated_at="updated",
        source_conversation_id=8,
        source_message_id=21,
    )

    assert converter(artifact) == {
        "id": 3,
        "title": "Report",
        "artifact_type": "report",
        "content": "# Full content",
        "creator_name": "Alice",
        "created_at": "created",
        "updated_at": "updated",
        "source_conversation_id": 8,
        "source_message_id": 21,
    }


@pytest.mark.parametrize(
    ("conversation_id", "message_id", "expected"),
    [
        (8, 21, ("Source conversation: #8", "Assistant message: #21")),
        (
            8,
            None,
            (
                "Source conversation: #8",
                "Source message is no longer available.",
            ),
        ),
        (
            None,
            None,
            (
                "Source conversation is no longer available.",
                "Source message is no longer available.",
            ),
        ),
    ],
)
def test_source_information_handles_present_and_deleted_sources(
    conversation_id,
    message_id,
    expected,
):
    formatter = load_page_function("format_source_information")

    assert formatter(conversation_id, message_id) == expected


def test_selected_state_contains_only_integer_id_and_is_revalidated():
    source = load_page_source()

    assert 'SELECTED_ARTIFACT_STATE_KEY = "artifacts_selected_artifact_id"' in source
    assert "isinstance(selected_artifact_id, bool)" in source
    assert "selected_artifact_id not in artifact_ids" in source
    assert "key=SELECTED_ARTIFACT_STATE_KEY" in source
    assert 'session_state["artifact_rows"]' not in source
    assert 'session_state["artifact_detail"]' not in source


def test_selector_uses_service_order_and_plain_integer_options():
    source = load_page_source()

    assert "for artifact in artifacts" in source
    assert '"id": artifact.id' in source
    assert "options=list(artifact_labels)" in source
    assert "format_func=artifact_labels.__getitem__" in source
    assert ".sort(" not in source
    assert "sorted(" not in source


def test_empty_state_is_safe_and_does_not_create_data():
    source = load_page_source()

    assert "No artifacts have been saved in this workspace yet." in source
    assert "save a successful assistant response" in source
    assert "create_artifact" not in source


def test_detail_displays_required_fields_and_markdown_without_unsafe_html():
    source = load_page_source()

    for field in (
        '["title"]',
        '["artifact_type"]',
        '["creator_name"]',
        '["created_at"]',
        '["updated_at"]',
        '["content"]',
    ):
        assert field in source
    assert 'st.markdown(artifact_detail["content"])' in source
    assert "unsafe_allow_html" not in source


def test_errors_clear_invalid_selection_and_use_safe_messages():
    source = load_page_source()

    assert "ArtifactNotFoundError" in source
    assert "WorkspaceServiceError" in source
    assert "SQLAlchemyError" in source
    assert "st.session_state.pop(SELECTED_ARTIFACT_STATE_KEY, None)" in source
    assert "traceback" not in source
    assert "str(error)" not in source
