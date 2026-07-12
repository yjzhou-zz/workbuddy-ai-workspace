from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database
from src.skill_loader import SkillDefinition
from src.skill_registry import SkillRegistry
from src.system_prompt_service import set_workspace_system_prompt
from src.models import User, Workspace, WorkspaceMember
from src.workspace_service import WorkspaceAccessError
from src.workspace_context_builder import (
    InvalidContextInputError,
    WorkspaceContextBuilder,
    WorkspaceContextBuilderError,
)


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


def test_non_empty_file_ids_reach_not_implemented(
    builder,
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context

    with pytest.raises(NotImplementedError, match="not implemented"):
        build(
            builder,
            session,
            workspace_id=workspace.id,
            actor_user_id=owner.id,
            selected_file_ids=[3, 1, 2],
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
