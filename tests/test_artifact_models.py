import time

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database
from src.models import (
    Artifact,
    ChatMessage,
    Conversation,
    User,
    Workspace,
    WorkspaceMember,
)


@pytest.fixture
def database_engine(tmp_path):
    database_path = tmp_path / "test_artifact_models.db"
    engine = create_engine_for_url(f"sqlite:///{database_path.as_posix()}")
    initialize_database(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def artifact_context(database_engine):
    with Session(database_engine) as session:
        owner = User(display_name="Artifact Owner")
        other_owner = User(display_name="Other Artifact Owner")
        workspace = Workspace(name="Artifact Workspace", creator=owner)
        other_workspace = Workspace(
            name="Other Artifact Workspace",
            creator=other_owner,
        )
        workspace.memberships.append(
            WorkspaceMember(user=owner, role="owner")
        )
        other_workspace.memberships.append(
            WorkspaceMember(user=other_owner, role="owner")
        )
        session.add_all([workspace, other_workspace])
        session.commit()
        yield session, workspace, owner, other_workspace, other_owner


def create_conversation_and_message(session, workspace, creator):
    conversation = Conversation(workspace=workspace, creator=creator)
    message = ChatMessage(
        conversation=conversation,
        role="assistant",
        content="Source answer",
    )
    session.add(conversation)
    session.add(message)
    session.commit()
    return conversation, message


def create_artifact(
    session,
    workspace,
    creator,
    *,
    artifact_type=None,
    source_conversation=None,
    source_message=None,
    title="Saved result",
    content="Artifact content",
):
    values = {
        "workspace": workspace,
        "creator": creator,
        "source_conversation": source_conversation,
        "source_message": source_message,
        "title": title,
        "content": content,
    }
    if artifact_type is not None:
        values["artifact_type"] = artifact_type
    artifact = Artifact(**values)
    session.add(artifact)
    session.commit()
    return artifact


def test_initialize_database_creates_artifacts_table(database_engine):
    assert "artifacts" in inspect(database_engine).get_table_names()


def test_artifact_links_workspace_creator_and_text_fields(artifact_context):
    session, workspace, owner, _, _ = artifact_context
    long_content = "Long artifact 内容\n" * 10000

    artifact = create_artifact(
        session,
        workspace,
        owner,
        title="Architecture report",
        content=long_content,
    )
    artifact_id = artifact.id
    session.expire_all()
    stored = session.get(Artifact, artifact_id)

    assert stored.workspace_id == workspace.id
    assert stored.workspace is workspace
    assert stored.created_by_user_id == owner.id
    assert stored.creator is owner
    assert stored.title == "Architecture report"
    assert stored.content == long_content


def test_artifact_type_defaults_to_markdown(artifact_context):
    session, workspace, owner, _, _ = artifact_context

    artifact = create_artifact(session, workspace, owner)

    assert artifact.artifact_type == "markdown"


@pytest.mark.parametrize(
    "artifact_type",
    ["markdown", "summary", "report", "code"],
)
def test_supported_artifact_types_are_saved(artifact_context, artifact_type):
    session, workspace, owner, _, _ = artifact_context

    artifact = create_artifact(
        session,
        workspace,
        owner,
        artifact_type=artifact_type,
    )

    assert artifact.artifact_type == artifact_type


def test_invalid_artifact_type_is_rejected(artifact_context):
    session, workspace, owner, _, _ = artifact_context
    session.add(
        Artifact(
            workspace=workspace,
            creator=owner,
            title="Invalid",
            artifact_type="html",
            content="Invalid type",
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_source_references_are_nullable(artifact_context):
    session, workspace, owner, _, _ = artifact_context

    artifact = create_artifact(session, workspace, owner)

    assert artifact.source_conversation_id is None
    assert artifact.source_message_id is None
    assert artifact.source_conversation is None
    assert artifact.source_message is None


def test_artifact_links_source_conversation_and_message(artifact_context):
    session, workspace, owner, _, _ = artifact_context
    conversation, message = create_conversation_and_message(
        session,
        workspace,
        owner,
    )

    artifact = create_artifact(
        session,
        workspace,
        owner,
        source_conversation=conversation,
        source_message=message,
    )

    assert artifact.source_conversation_id == conversation.id
    assert artifact.source_conversation is conversation
    assert artifact.source_message_id == message.id
    assert artifact.source_message is message


def test_artifact_timestamps_are_generated_and_updated(artifact_context):
    session, workspace, owner, _, _ = artifact_context
    artifact = create_artifact(session, workspace, owner)
    original_updated_at = artifact.updated_at

    time.sleep(0.01)
    artifact.title = "Updated title"
    session.commit()
    session.refresh(artifact)

    assert artifact.created_at is not None
    assert artifact.updated_at >= original_updated_at


def test_artifacts_are_isolated_between_workspaces(artifact_context):
    session, workspace, owner, other_workspace, other_owner = artifact_context
    first = create_artifact(session, workspace, owner, title="First")
    second = create_artifact(
        session,
        other_workspace,
        other_owner,
        title="Second",
    )

    first_workspace_artifacts = list(
        session.scalars(
            select(Artifact).where(Artifact.workspace_id == workspace.id)
        )
    )

    assert first_workspace_artifacts == [first]
    assert second not in first_workspace_artifacts


def test_deleting_workspace_cascades_only_its_artifacts(artifact_context):
    session, workspace, owner, other_workspace, other_owner = artifact_context
    deleted = create_artifact(session, workspace, owner)
    retained = create_artifact(session, other_workspace, other_owner)
    deleted_id = deleted.id

    session.delete(workspace)
    session.commit()

    assert session.get(Artifact, deleted_id) is None
    assert session.get(Artifact, retained.id) is retained


def test_deleting_source_conversation_preserves_artifact_and_nulls_sources(
    artifact_context,
):
    session, workspace, owner, _, _ = artifact_context
    conversation, message = create_conversation_and_message(
        session,
        workspace,
        owner,
    )
    artifact = create_artifact(
        session,
        workspace,
        owner,
        source_conversation=conversation,
        source_message=message,
    )
    artifact_id = artifact.id

    session.delete(conversation)
    session.commit()
    session.expire_all()
    stored = session.get(Artifact, artifact_id)

    assert stored is not None
    assert stored.source_conversation_id is None
    assert stored.source_message_id is None


def test_deleting_source_message_preserves_artifact_and_nulls_message(
    artifact_context,
):
    session, workspace, owner, _, _ = artifact_context
    conversation, message = create_conversation_and_message(
        session,
        workspace,
        owner,
    )
    artifact = create_artifact(
        session,
        workspace,
        owner,
        source_conversation=conversation,
        source_message=message,
    )
    artifact_id = artifact.id

    session.delete(message)
    session.commit()
    session.expire_all()
    stored = session.get(Artifact, artifact_id)

    assert stored is not None
    assert stored.source_conversation_id == conversation.id
    assert stored.source_message_id is None


def test_deleting_artifact_does_not_affect_source_chat(artifact_context):
    session, workspace, owner, _, _ = artifact_context
    conversation, message = create_conversation_and_message(
        session,
        workspace,
        owner,
    )
    artifact = create_artifact(
        session,
        workspace,
        owner,
        source_conversation=conversation,
        source_message=message,
    )
    conversation_id = conversation.id
    message_id = message.id

    session.delete(artifact)
    session.commit()

    assert session.get(Conversation, conversation_id) is conversation
    assert session.get(ChatMessage, message_id) is message
