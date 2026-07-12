from datetime import datetime, timezone
import inspect

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from src.artifact_service import (
    ArtifactNotFoundError,
    InvalidArtifactInputError,
    InvalidArtifactSourceError,
    create_artifact_from_assistant_message,
    get_workspace_artifact,
    list_workspace_artifacts,
)
from src.db import create_engine_for_url, initialize_database
from src.models import (
    Artifact,
    ChatMessage,
    Conversation,
    User,
    Workspace,
    WorkspaceMember,
)
from src.workspace_service import WorkspaceAccessError


@pytest.fixture
def session(tmp_path):
    database_path = tmp_path / "test_artifact_service.db"
    engine = create_engine_for_url(f"sqlite:///{database_path.as_posix()}")
    initialize_database(engine)
    with Session(engine) as database_session:
        yield database_session
    engine.dispose()


@pytest.fixture
def workspace_context(session):
    owner = User(display_name="Owner")
    member = User(display_name="Member")
    non_member = User(display_name="Non-member")
    other_owner = User(display_name="Other Owner")
    workspace = Workspace(name="Workspace A", creator=owner)
    other_workspace = Workspace(name="Workspace B", creator=other_owner)
    workspace.memberships.extend(
        [
            WorkspaceMember(user=owner, role="owner"),
            WorkspaceMember(user=member, role="member"),
        ]
    )
    other_workspace.memberships.extend(
        [
            WorkspaceMember(user=other_owner, role="owner"),
            WorkspaceMember(user=owner, role="member"),
        ]
    )
    session.add_all([workspace, other_workspace, non_member])
    session.commit()
    return workspace, owner, member, non_member, other_workspace, other_owner


def create_message(session, workspace, creator, role="assistant", content="Answer"):
    conversation = Conversation(workspace=workspace, creator=creator)
    message = ChatMessage(
        conversation=conversation,
        role=role,
        content=content,
        created_by=creator if role == "user" else None,
    )
    session.add(conversation)
    session.add(message)
    session.commit()
    return conversation, message


def create_from_message(
    session,
    workspace,
    actor,
    message,
    title="Saved answer",
    artifact_type="markdown",
):
    return create_artifact_from_assistant_message(
        session,
        workspace.id,
        actor.id,
        message.id,
        title,
        artifact_type,
    )


def artifact_count(session):
    return session.scalar(select(func.count()).select_from(Artifact))


@pytest.mark.parametrize("actor_index", [1, 2])
def test_owner_and_member_create_artifact_with_fixed_creator(
    session, workspace_context, actor_index
):
    workspace, owner, member, _, _, _ = workspace_context
    actor = (workspace, owner, member)[actor_index]
    conversation, message = create_message(session, workspace, owner)

    artifact = create_from_message(session, workspace, actor, message)

    assert artifact.created_by_user_id == actor.id
    assert artifact.source_conversation_id == conversation.id
    assert artifact.source_message_id == message.id
    assert artifact.content == message.content
    parameters = inspect.signature(
        create_artifact_from_assistant_message
    ).parameters
    assert "created_by_user_id" not in parameters
    assert "source_conversation_id" not in parameters
    assert "content" not in parameters


def test_non_member_cannot_create_and_nothing_is_written(
    session, workspace_context
):
    workspace, owner, _, non_member, _, _ = workspace_context
    _, message = create_message(session, workspace, owner)

    with pytest.raises(WorkspaceAccessError):
        create_from_message(session, workspace, non_member, message)

    assert artifact_count(session) == 0


def test_creation_does_not_modify_source_message_or_conversation(
    session, workspace_context
):
    workspace, owner, _, _, _, _ = workspace_context
    conversation, message = create_message(session, workspace, owner)
    old_time = datetime(2000, 1, 1, tzinfo=timezone.utc)
    conversation.updated_at = old_time
    original_message_values = (message.role, message.content, message.status)
    session.commit()

    create_from_message(session, workspace, owner, message)
    session.refresh(conversation)
    session.refresh(message)

    assert conversation.updated_at == old_time.replace(tzinfo=None)
    assert (message.role, message.content, message.status) == original_message_values


def test_user_message_is_rejected(session, workspace_context):
    workspace, owner, _, _, _, _ = workspace_context
    _, message = create_message(session, workspace, owner, role="user")

    with pytest.raises(InvalidArtifactSourceError):
        create_from_message(session, workspace, owner, message)

    assert artifact_count(session) == 0


def test_missing_and_cross_workspace_sources_are_rejected(
    session, workspace_context
):
    workspace, owner, _, _, other_workspace, other_owner = workspace_context
    _, other_message = create_message(
        session, other_workspace, other_owner
    )

    with pytest.raises(InvalidArtifactSourceError):
        create_artifact_from_assistant_message(
            session, workspace.id, owner.id, 999999, "Missing"
        )
    with pytest.raises(InvalidArtifactSourceError) as error_info:
        create_artifact_from_assistant_message(
            session,
            workspace.id,
            owner.id,
            other_message.id,
            "Cross Workspace",
        )

    assert "Workspace B" not in str(error_info.value)
    assert artifact_count(session) == 0


def test_blank_historical_assistant_content_is_rejected(
    session, workspace_context
):
    workspace, owner, _, _, _, _ = workspace_context
    _, message = create_message(session, workspace, owner, content="   ")

    with pytest.raises(InvalidArtifactSourceError, match="no usable content"):
        create_from_message(session, workspace, owner, message)

    assert artifact_count(session) == 0


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Valid title", "Valid title"),
        ("  Trimmed title  ", "Trimmed title"),
        ("Internal   spaces", "Internal   spaces"),
    ],
)
def test_title_is_normalized_without_changing_internal_spaces(
    session, workspace_context, title, expected
):
    workspace, owner, _, _, _, _ = workspace_context
    _, message = create_message(session, workspace, owner)

    artifact = create_from_message(
        session, workspace, owner, message, title=title
    )

    assert artifact.title == expected


@pytest.mark.parametrize("title", ["", "   ", None, 1, "x" * 201])
def test_invalid_title_is_rejected_before_write(
    session, workspace_context, title
):
    workspace, owner, _, _, _, _ = workspace_context
    _, message = create_message(session, workspace, owner)

    with pytest.raises(InvalidArtifactInputError, match="title"):
        create_from_message(session, workspace, owner, message, title=title)

    assert artifact_count(session) == 0


@pytest.mark.parametrize(
    ("artifact_type", "expected"),
    [
        ("markdown", "markdown"),
        ("summary", "summary"),
        ("report", "report"),
        ("code", "code"),
        ("  SUMMARY  ", "summary"),
    ],
)
def test_supported_artifact_types_are_normalized(
    session, workspace_context, artifact_type, expected
):
    workspace, owner, _, _, _, _ = workspace_context
    _, message = create_message(session, workspace, owner)

    artifact = create_from_message(
        session,
        workspace,
        owner,
        message,
        artifact_type=artifact_type,
    )

    assert artifact.artifact_type == expected


def test_default_artifact_type_is_markdown(session, workspace_context):
    workspace, owner, _, _, _, _ = workspace_context
    _, message = create_message(session, workspace, owner)

    artifact = create_artifact_from_assistant_message(
        session, workspace.id, owner.id, message.id, "Default"
    )

    assert artifact.artifact_type == "markdown"


@pytest.mark.parametrize("artifact_type", ["html", "", None, 1])
def test_invalid_artifact_type_is_rejected_before_write(
    session, workspace_context, artifact_type
):
    workspace, owner, _, _, _, _ = workspace_context
    _, message = create_message(session, workspace, owner)

    with pytest.raises(InvalidArtifactInputError, match="artifact_type"):
        create_from_message(
            session,
            workspace,
            owner,
            message,
            artifact_type=artifact_type,
        )

    assert artifact_count(session) == 0


@pytest.mark.parametrize("actor_index", [1, 2])
def test_owner_and_member_list_only_workspace_artifacts(
    session, workspace_context, actor_index
):
    workspace, owner, member, _, other_workspace, other_owner = workspace_context
    actor = (workspace, owner, member)[actor_index]
    _, message = create_message(session, workspace, owner)
    _, other_message = create_message(session, other_workspace, other_owner)
    artifact = create_from_message(session, workspace, owner, message)
    other_artifact = create_from_message(
        session, other_workspace, other_owner, other_message
    )

    results = list_workspace_artifacts(session, workspace.id, actor.id)

    assert results == [artifact]
    assert other_artifact not in results


def test_non_member_cannot_list_and_empty_workspace_is_empty(
    session, workspace_context
):
    workspace, owner, _, non_member, other_workspace, _ = workspace_context

    with pytest.raises(WorkspaceAccessError):
        list_workspace_artifacts(session, workspace.id, non_member.id)

    assert list_workspace_artifacts(
        session, other_workspace.id, owner.id
    ) == []


def test_artifact_list_is_stably_sorted(session, workspace_context):
    workspace, owner, _, _, _, _ = workspace_context
    _, first_message = create_message(session, workspace, owner)
    _, second_message = create_message(session, workspace, owner)
    first = create_from_message(session, workspace, owner, first_message)
    second = create_from_message(session, workspace, owner, second_message)
    same_time = datetime(2000, 1, 1, tzinfo=timezone.utc)
    first.updated_at = same_time
    second.updated_at = same_time
    session.commit()

    assert list_workspace_artifacts(
        session, workspace.id, owner.id
    ) == [second, first]


@pytest.mark.parametrize("actor_index", [1, 2])
def test_owner_and_member_get_workspace_artifact(
    session, workspace_context, actor_index
):
    workspace, owner, member, _, _, _ = workspace_context
    actor = (workspace, owner, member)[actor_index]
    _, message = create_message(session, workspace, owner)
    artifact = create_from_message(session, workspace, owner, message)

    assert get_workspace_artifact(
        session, workspace.id, artifact.id, actor.id
    ) is artifact


def test_get_rejects_non_member_missing_and_wrong_workspace(
    session, workspace_context
):
    workspace, owner, _, non_member, other_workspace, _ = workspace_context
    _, message = create_message(session, workspace, owner)
    artifact = create_from_message(session, workspace, owner, message)

    with pytest.raises(WorkspaceAccessError):
        get_workspace_artifact(
            session, workspace.id, artifact.id, non_member.id
        )
    with pytest.raises(ArtifactNotFoundError):
        get_workspace_artifact(
            session, other_workspace.id, artifact.id, owner.id
        )
    with pytest.raises(ArtifactNotFoundError):
        get_workspace_artifact(
            session, workspace.id, 999999, owner.id
        )


def test_database_failure_rolls_back_without_changing_source(
    session, workspace_context, monkeypatch
):
    workspace, owner, _, _, _, _ = workspace_context
    conversation, message = create_message(session, workspace, owner)
    original = (conversation.updated_at, message.content, message.status)
    original_rollback = session.rollback
    rollback_called = False

    def fail_commit():
        raise SQLAlchemyError("simulated commit failure")

    def track_rollback():
        nonlocal rollback_called
        rollback_called = True
        original_rollback()

    monkeypatch.setattr(session, "commit", fail_commit)
    monkeypatch.setattr(session, "rollback", track_rollback)

    with pytest.raises(SQLAlchemyError):
        create_from_message(session, workspace, owner, message)

    assert rollback_called is True
    assert artifact_count(session) == 0
    session.refresh(conversation)
    session.refresh(message)
    assert (conversation.updated_at, message.content, message.status) == original
