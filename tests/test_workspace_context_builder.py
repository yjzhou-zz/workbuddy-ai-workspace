from pathlib import Path
from types import SimpleNamespace

import fitz
import pytest
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database
from src.document_parser import UnsupportedDocumentTypeError
from src.file_service import (
    SharedFileNotFoundError,
    create_file_record,
    create_shared_file_from_upload,
)
from src.llm_config import LLMConfig
from src.llm_service import LLMService
from src.skill_loader import SkillDefinition
from src.skill_registry import SkillRegistry
from src.system_prompt_service import set_workspace_system_prompt
from src.models import User, Workspace, WorkspaceMember
from src.workspace_service import WorkspaceAccessError
from src.workspace_context_builder import (
    ContextFileDecodeError,
    InvalidContextInputError,
    WorkspaceContextBuilder,
    WorkspaceContextBuilderError,
)
from src.storage_service import StoredFileNotFoundError, resolve_storage_path


@pytest.fixture
def registry():
    definition = SkillDefinition(
        name="example-skill",
        description="Example skill.",
        instructions="Follow the selected skill workflow.",
        source_path=Path("skills/example-skill/SKILL.md"),
    )
    return SkillRegistry([definition])


@pytest.fixture
def session():
    engine = create_engine_for_url("sqlite:///:memory:")
    initialize_database(engine)
    with Session(engine) as database_session:
        yield database_session
    engine.dispose()


@pytest.fixture
def workspace_context(session):
    owner = User(display_name="Owner")
    member = User(display_name="Member")
    non_member = User(display_name="Non-member")
    workspace = Workspace(name="Context Workspace", creator=owner)
    workspace.memberships.extend(
        [
            WorkspaceMember(user=owner, role="owner"),
            WorkspaceMember(user=member, role="member"),
        ]
    )
    session.add_all([workspace, non_member])
    session.commit()
    return workspace, owner, member, non_member


@pytest.fixture
def builder(registry):
    return WorkspaceContextBuilder(registry)


def build(builder, session=None, **changes):
    arguments = {
        "session": object() if session is None else session,
        "workspace_id": 1,
        "actor_user_id": 2,
        "skill_name": "  example-skill  ",
        "selected_file_ids": [3, 1, 2],
        "user_request": "  Summarize these files.  ",
    }
    arguments.update(changes)
    return builder.build_messages(**arguments)


def make_pdf_bytes(page_texts):
    with fitz.open() as document:
        for text in page_texts:
            page = document.new_page()
            if text:
                page.insert_text((72, 72), text)
        return document.tobytes()


def upload_context_file(
    session,
    workspace,
    uploader,
    storage_root,
    filename,
    content,
):
    return create_shared_file_from_upload(
        session,
        workspace.id,
        uploader.id,
        filename,
        content,
        storage_root,
    )


def test_valid_construction_preserves_dependencies(registry):
    builder = WorkspaceContextBuilder(registry)

    assert builder.skill_registry is registry
    assert builder.storage_root is None
    assert issubclass(InvalidContextInputError, WorkspaceContextBuilderError)


def test_invalid_registry_is_rejected():
    with pytest.raises(InvalidContextInputError, match="skill_registry"):
        WorkspaceContextBuilder(object())


def test_storage_root_is_converted_to_path(registry):
    builder = WorkspaceContextBuilder(registry, "custom-storage")

    assert builder.storage_root == Path("custom-storage")


@pytest.mark.parametrize("field_name", ["workspace_id", "actor_user_id"])
@pytest.mark.parametrize("value", [0, -1, True, False, 1.5, "1", None])
def test_invalid_actor_or_workspace_id_is_rejected(
    builder,
    field_name,
    value,
):
    with pytest.raises(InvalidContextInputError, match=field_name):
        build(builder, **{field_name: value})


@pytest.mark.parametrize("value", ["", "   ", None, 1])
def test_empty_or_invalid_skill_name_is_rejected(builder, value):
    with pytest.raises(InvalidContextInputError, match="skill_name"):
        build(builder, skill_name=value)


@pytest.mark.parametrize("value", ["", "   ", None, 1])
def test_empty_or_invalid_user_request_is_rejected(builder, value):
    with pytest.raises(InvalidContextInputError, match="user_request"):
        build(builder, user_request=value)


@pytest.mark.parametrize("value", [None, 1, {1, 2}, (item for item in [1])])
def test_non_sequence_file_ids_are_rejected(builder, value):
    with pytest.raises(InvalidContextInputError, match="selected_file_ids"):
        build(builder, selected_file_ids=value)


def test_string_file_ids_are_rejected(builder):
    with pytest.raises(InvalidContextInputError, match="selected_file_ids"):
        build(builder, selected_file_ids="123")


@pytest.mark.parametrize("file_id", ["1", 1.5, None, 0, -1, True, False])
def test_invalid_file_id_is_rejected(builder, file_id):
    with pytest.raises(InvalidContextInputError, match="file_id"):
        build(builder, selected_file_ids=[file_id])


def test_duplicate_file_id_is_rejected(builder):
    with pytest.raises(InvalidContextInputError, match="duplicates"):
        build(builder, selected_file_ids=[3, 1, 3])


@pytest.mark.parametrize("actor_index", [1, 2])
def test_owner_and_member_can_build_messages(
    builder,
    session,
    workspace_context,
    actor_index,
):
    workspace, owner, member, _ = workspace_context
    actor = (workspace, owner, member)[actor_index]

    messages = build(
        builder,
        session,
        workspace_id=workspace.id,
        actor_user_id=actor.id,
        selected_file_ids=[],
    )

    assert [message["role"] for message in messages] == ["system", "user"]


def test_non_member_is_rejected(builder, session, workspace_context):
    workspace, _, _, non_member = workspace_context

    with pytest.raises(WorkspaceAccessError):
        build(
            builder,
            session,
            workspace_id=workspace.id,
            actor_user_id=non_member.id,
            selected_file_ids=[],
        )


def test_workspace_prompt_is_added(builder, session, workspace_context):
    workspace, owner, _, _ = workspace_context
    set_workspace_system_prompt(
        session,
        workspace.id,
        owner.id,
        "Use Workspace-specific guidance.",
    )

    messages = build(
        builder,
        session,
        workspace_id=workspace.id,
        actor_user_id=owner.id,
        selected_file_ids=[],
    )

    assert "Workspace Instructions" in messages[0]["content"]
    assert "Use Workspace-specific guidance." in messages[0]["content"]


def test_missing_workspace_prompt_is_allowed(
    builder,
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context

    messages = build(
        builder,
        session,
        workspace_id=workspace.id,
        actor_user_id=owner.id,
        selected_file_ids=[],
    )

    assert "Workspace Instructions" in messages[0]["content"]


def test_skill_instructions_are_added_without_source_path(
    builder,
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context

    messages = build(
        builder,
        session,
        workspace_id=workspace.id,
        actor_user_id=owner.id,
        selected_file_ids=[],
    )

    content = messages[0]["content"]
    assert "Selected Skill Instructions" in content
    assert "Follow the selected skill workflow." in content
    assert "SKILL.md" not in content


def test_user_request_is_normalized_in_user_message(
    builder,
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context

    messages = build(
        builder,
        session,
        workspace_id=workspace.id,
        actor_user_id=owner.id,
        selected_file_ids=[],
        user_request="  Prepare a summary.  ",
    )

    assert messages[1] == {"role": "user", "content": "Prepare a summary."}


def test_pdf_content_and_filename_are_added(
    registry,
    session,
    workspace_context,
    tmp_path,
):
    workspace, owner, _, _ = workspace_context
    builder = WorkspaceContextBuilder(registry, tmp_path)
    shared_file = upload_context_file(
        session,
        workspace,
        owner,
        tmp_path,
        "requirements.pdf",
        make_pdf_bytes(["Second page", "", "Final page"]),
    )

    messages = build(
        builder,
        session,
        workspace_id=workspace.id,
        actor_user_id=owner.id,
        selected_file_ids=[shared_file.id],
    )

    user_content = messages[1]["content"]
    assert "[File: requirements.pdf]" in user_content
    assert user_content.index("Second page") < user_content.index("Final page")
    assert shared_file.relative_path not in user_content
    assert shared_file.stored_filename not in user_content


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("notes.txt", "Plain UTF-8 text."),
        ("guide.md", "# Markdown Guide"),
    ],
)
def test_text_and_markdown_content_are_added(
    registry,
    session,
    workspace_context,
    tmp_path,
    filename,
    content,
):
    workspace, owner, _, _ = workspace_context
    builder = WorkspaceContextBuilder(registry, tmp_path)
    shared_file = upload_context_file(
        session, workspace, owner, tmp_path, filename, content.encode("utf-8")
    )

    messages = build(
        builder,
        session,
        workspace_id=workspace.id,
        actor_user_id=owner.id,
        selected_file_ids=[shared_file.id],
    )

    assert f"[File: {filename}]" in messages[1]["content"]
    assert content in messages[1]["content"]


def test_multiple_files_keep_selected_order(
    registry, session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    builder = WorkspaceContextBuilder(registry, tmp_path)
    first = upload_context_file(
        session, workspace, owner, tmp_path, "first.txt", b"First"
    )
    second = upload_context_file(
        session, workspace, owner, tmp_path, "second.md", b"Second"
    )

    messages = build(
        builder,
        session,
        workspace_id=workspace.id,
        actor_user_id=owner.id,
        selected_file_ids=[second.id, first.id],
    )

    content = messages[1]["content"]
    assert content.index("[File: second.md]") < content.index("[File: first.txt]")
    assert content.startswith("Reference Files")
    assert "Current Task\n\nSummarize these files." in content


def test_file_from_other_workspace_is_rejected(
    registry, session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    other_workspace = Workspace(name="Other", creator=owner)
    other_workspace.memberships.append(WorkspaceMember(user=owner, role="owner"))
    session.add(other_workspace)
    session.commit()
    shared_file = upload_context_file(
        session, other_workspace, owner, tmp_path, "private.txt", b"Private"
    )

    with pytest.raises(SharedFileNotFoundError):
        build(
            WorkspaceContextBuilder(registry, tmp_path),
            session,
            workspace_id=workspace.id,
            actor_user_id=owner.id,
            selected_file_ids=[shared_file.id],
        )


def test_unsupported_file_type_is_rejected(
    registry, session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    shared_file = create_file_record(
        session,
        workspace.id,
        owner.id,
        "data.csv",
        "data.csv",
        f"workspaces/{workspace.id}/files/data.csv",
        4,
    )

    with pytest.raises(UnsupportedDocumentTypeError):
        build(
            WorkspaceContextBuilder(registry, tmp_path),
            session,
            workspace_id=workspace.id,
            actor_user_id=owner.id,
            selected_file_ids=[shared_file.id],
        )


def test_non_utf8_text_is_rejected(
    registry, session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    shared_file = upload_context_file(
        session, workspace, owner, tmp_path, "binary.txt", b"\xff\xfe"
    )

    with pytest.raises(ContextFileDecodeError, match="binary.txt"):
        build(
            WorkspaceContextBuilder(registry, tmp_path),
            session,
            workspace_id=workspace.id,
            actor_user_id=owner.id,
            selected_file_ids=[shared_file.id],
        )


def test_missing_stored_file_error_propagates(
    registry, session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    shared_file = upload_context_file(
        session, workspace, owner, tmp_path, "missing.txt", b"content"
    )
    resolve_storage_path(shared_file.relative_path, tmp_path).unlink()

    with pytest.raises(StoredFileNotFoundError):
        build(
            WorkspaceContextBuilder(registry, tmp_path),
            session,
            workspace_id=workspace.id,
            actor_user_id=owner.id,
            selected_file_ids=[shared_file.id],
        )


def test_messages_match_llm_service_input_shape(
    builder,
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context

    messages = build(
        builder,
        session,
        workspace_id=workspace.id,
        actor_user_id=owner.id,
        selected_file_ids=[],
    )

    assert isinstance(messages, list)
    assert all(set(message) == {"role", "content"} for message in messages)
    assert all(isinstance(message["content"], str) for message in messages)


def test_builder_messages_pass_directly_to_offline_llm_service(
    registry, session, workspace_context
):
    workspace, owner, _, _ = workspace_context
    messages = build(
        WorkspaceContextBuilder(registry), session,
        workspace_id=workspace.id, actor_user_id=owner.id,
        selected_file_ids=[],
    )
    calls = []

    class FakeCompletions:
        def create(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(choices=[SimpleNamespace(
                message=SimpleNamespace(content="Offline answer")
            )])

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions())
    )
    service = LLMService(
        LLMConfig(
            base_url="https://offline.invalid/v1",
            api_key="integration-secret-key",
            model="integration-model",
            timeout=5,
        ),
        client_factory=lambda **kwargs: fake_client,
    )

    assert service.generate_text(messages) == "Offline answer"
    assert calls == [{"model": "integration-model", "messages": messages}]


def test_two_workspaces_keep_prompts_and_files_strictly_isolated(
    registry, session, tmp_path
):
    owner_a = User(display_name="Owner A")
    owner_b = User(display_name="Owner B")
    workspace_a = Workspace(name="Workspace A", creator=owner_a)
    workspace_b = Workspace(name="Workspace B", creator=owner_b)
    workspace_a.memberships.append(WorkspaceMember(user=owner_a, role="owner"))
    workspace_b.memberships.append(WorkspaceMember(user=owner_b, role="owner"))
    session.add_all([workspace_a, workspace_b])
    session.commit()
    set_workspace_system_prompt(session, workspace_a.id, owner_a.id, "PROMPT-ONLY-A")
    set_workspace_system_prompt(session, workspace_b.id, owner_b.id, "PROMPT-ONLY-B")
    file_a = upload_context_file(
        session, workspace_a, owner_a, tmp_path, "only-a.txt", b"CONTENT-ONLY-A"
    )
    file_b = upload_context_file(
        session, workspace_b, owner_b, tmp_path, "only-b.md", b"CONTENT-ONLY-B"
    )
    builder = WorkspaceContextBuilder(registry, tmp_path)

    messages_a = build(
        builder, session, workspace_id=workspace_a.id,
        actor_user_id=owner_a.id, selected_file_ids=[file_a.id],
    )
    messages_b = build(
        builder, session, workspace_id=workspace_b.id,
        actor_user_id=owner_b.id, selected_file_ids=[file_b.id],
    )
    text_a = "\n".join(message["content"] for message in messages_a)
    text_b = "\n".join(message["content"] for message in messages_b)

    assert all(value in text_a for value in ["PROMPT-ONLY-A", "only-a.txt", "CONTENT-ONLY-A"])
    assert all(value not in text_a for value in ["PROMPT-ONLY-B", "only-b.md", "CONTENT-ONLY-B"])
    assert all(value in text_b for value in ["PROMPT-ONLY-B", "only-b.md", "CONTENT-ONLY-B"])
    assert all(value not in text_b for value in ["PROMPT-ONLY-A", "only-a.txt", "CONTENT-ONLY-A"])


def test_non_member_cannot_build_or_learn_context_details(
    registry, session, workspace_context, tmp_path
):
    workspace, owner, _, non_member = workspace_context
    set_workspace_system_prompt(
        session, workspace.id, owner.id, "HIDDEN-WORKSPACE-PROMPT"
    )
    shared_file = upload_context_file(
        session, workspace, owner, tmp_path,
        "hidden-file.txt", b"HIDDEN-FILE-CONTENT",
    )

    with pytest.raises(WorkspaceAccessError) as error_info:
        build(
            WorkspaceContextBuilder(registry, tmp_path), session,
            workspace_id=workspace.id, actor_user_id=non_member.id,
            selected_file_ids=[shared_file.id],
        )

    error_text = str(error_info.value)
    assert "HIDDEN-WORKSPACE-PROMPT" not in error_text
    assert "hidden-file.txt" not in error_text
    assert "HIDDEN-FILE-CONTENT" not in error_text


def test_final_message_sections_and_internal_values_are_constrained(
    registry, session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    set_workspace_system_prompt(session, workspace.id, owner.id, "Workspace policy.")
    shared_file = upload_context_file(
        session, workspace, owner, tmp_path, "reference.txt", b"Reference body."
    )
    messages = build(
        WorkspaceContextBuilder(registry, tmp_path), session,
        workspace_id=workspace.id, actor_user_id=owner.id,
        selected_file_ids=[shared_file.id], user_request="Current request.",
    )

    assert len(messages) == 2
    assert [message["role"] for message in messages] == ["system", "user"]
    system_content = messages[0]["content"]
    user_content = messages[1]["content"]
    assert system_content.count("Workspace Instructions") == 1
    assert system_content.count("Selected Skill Instructions") == 1
    assert "Reference Files" not in system_content
    assert "Current Task" not in system_content
    assert user_content.startswith("Reference Files")
    assert user_content.count("Current Task") == 1
    assert "Workspace Instructions" not in user_content
    assert "Selected Skill Instructions" not in user_content

    combined = system_content + "\n" + user_content
    forbidden_values = [
        shared_file.relative_path,
        shared_file.stored_filename,
        str(registry.get("example-skill").source_path),
        "integration-secret-key",
    ]
    assert all(value not in combined for value in forbidden_values)


def test_no_files_has_no_empty_reference_block(
    registry, session, workspace_context
):
    workspace, owner, _, _ = workspace_context
    messages = build(
        WorkspaceContextBuilder(registry), session,
        workspace_id=workspace.id, actor_user_id=owner.id,
        selected_file_ids=[], user_request="Only this task.",
    )

    assert len(messages) == 2
    assert messages[1] == {"role": "user", "content": "Only this task."}
    assert "Reference Files" not in messages[1]["content"]
    assert "[File:" not in messages[1]["content"]
