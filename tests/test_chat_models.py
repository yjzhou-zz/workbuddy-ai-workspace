import time

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database
from src.models import (
    ChatMessage,
    Conversation,
    User,
    Workspace,
    WorkspaceMember,
)


@pytest.fixture
def database_engine(tmp_path):
    database_path = tmp_path / "test_chat_models.db"
    engine = create_engine_for_url(f"sqlite:///{database_path.as_posix()}")
    initialize_database(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def chat_context(database_engine):
    with Session(database_engine) as session:
        owner = User(display_name="Chat Owner")
        second_owner = User(display_name="Second Chat Owner")
        workspace = Workspace(name="Chat Workspace", creator=owner)
        second_workspace = Workspace(
            name="Second Chat Workspace",
            creator=second_owner,
        )
        workspace.memberships.append(
            WorkspaceMember(user=owner, role="owner")
        )
        second_workspace.memberships.append(
            WorkspaceMember(user=second_owner, role="owner")
        )
        session.add_all([workspace, second_workspace])
        session.commit()
        yield session, workspace, owner, second_workspace, second_owner


def create_conversation(session, workspace, creator, title=None):
    conversation = Conversation(
        workspace=workspace,
        creator=creator,
        title=title,
    )
    session.add(conversation)
    session.commit()
    return conversation


def create_message(
    session,
    conversation,
    role,
    content="Message content",
    status=None,
    created_by=None,
    metadata_json=None,
):
    values = {
        "conversation": conversation,
        "role": role,
        "content": content,
        "created_by": created_by,
        "metadata_json": metadata_json,
    }
    if status is not None:
        values["status"] = status
    message = ChatMessage(**values)
    session.add(message)
    session.commit()
    return message


def test_initialize_database_creates_chat_tables(database_engine):
    table_names = set(inspect(database_engine).get_table_names())

    assert {"conversations", "chat_messages"} <= table_names


def test_conversation_links_workspace_creator_and_nullable_title(chat_context):
    session, workspace, owner, _, _ = chat_context

    conversation = create_conversation(session, workspace, owner)

    assert conversation.id is not None
    assert conversation.workspace_id == workspace.id
    assert conversation.workspace is workspace
    assert conversation.created_by_user_id == owner.id
    assert conversation.creator is owner
    assert conversation.title is None


def test_conversation_timestamps_are_generated_and_updated(chat_context):
    session, workspace, owner, _, _ = chat_context
    conversation = create_conversation(session, workspace, owner, "Initial")
    original_updated_at = conversation.updated_at

    time.sleep(0.01)
    conversation.title = "Updated"
    session.commit()
    session.refresh(conversation)

    assert conversation.created_at is not None
    assert conversation.updated_at is not None
    assert conversation.updated_at >= original_updated_at


def test_user_and_assistant_messages_support_expected_creators(chat_context):
    session, workspace, owner, _, _ = chat_context
    conversation = create_conversation(session, workspace, owner)

    user_message = create_message(
        session,
        conversation,
        "user",
        created_by=owner,
    )
    assistant_message = create_message(
        session,
        conversation,
        "assistant",
    )

    assert user_message.created_by_user_id == owner.id
    assert user_message.created_by is owner
    assert assistant_message.created_by_user_id is None
    assert assistant_message.created_by is None


def test_invalid_role_is_rejected_by_database(chat_context):
    session, workspace, owner, _, _ = chat_context
    conversation = create_conversation(session, workspace, owner)
    session.add(
        ChatMessage(
            conversation=conversation,
            role="system",
            content="Invalid role",
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_status_defaults_to_success(chat_context):
    session, workspace, owner, _, _ = chat_context
    conversation = create_conversation(session, workspace, owner)

    message = create_message(session, conversation, "assistant")

    assert message.status == "success"


@pytest.mark.parametrize("status", ["blocked", "failed"])
def test_supported_non_success_status_is_saved(chat_context, status):
    session, workspace, owner, _, _ = chat_context
    conversation = create_conversation(session, workspace, owner)

    message = create_message(
        session,
        conversation,
        "assistant",
        status=status,
    )

    assert message.status == status


def test_invalid_status_is_rejected_by_database(chat_context):
    session, workspace, owner, _, _ = chat_context
    conversation = create_conversation(session, workspace, owner)
    session.add(
        ChatMessage(
            conversation=conversation,
            role="assistant",
            status="pending",
            content="Invalid status",
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_long_content_is_preserved(chat_context):
    session, workspace, owner, _, _ = chat_context
    conversation = create_conversation(session, workspace, owner)
    content = "长文本 content\n" * 10000

    message = create_message(
        session,
        conversation,
        "assistant",
        content=content,
    )
    message_id = message.id
    session.expire_all()

    assert session.get(ChatMessage, message_id).content == content


def test_metadata_json_round_trips_as_mapping(chat_context):
    session, workspace, owner, _, _ = chat_context
    conversation = create_conversation(session, workspace, owner)
    metadata = {
        "model": "fake-model",
        "input_tokens": 6210,
        "output_budget": 2000,
        "context_status": "within_budget",
    }

    message = create_message(
        session,
        conversation,
        "assistant",
        metadata_json=metadata,
    )
    message_id = message.id
    session.expire_all()

    assert session.get(ChatMessage, message_id).metadata_json == metadata


def test_null_metadata_json_is_allowed(chat_context):
    session, workspace, owner, _, _ = chat_context
    conversation = create_conversation(session, workspace, owner)

    message = create_message(session, conversation, "assistant")

    assert message.metadata_json is None


def test_messages_remain_isolated_between_conversations(chat_context):
    session, workspace, owner, _, _ = chat_context
    first = create_conversation(session, workspace, owner, "First")
    second = create_conversation(session, workspace, owner, "Second")
    first_message = create_message(session, first, "user", "First message")
    second_message = create_message(session, second, "user", "Second message")

    first_messages = list(
        session.scalars(
            select(ChatMessage).where(
                ChatMessage.conversation_id == first.id
            )
        )
    )

    assert first_messages == [first_message]
    assert second_message not in first_messages


def test_conversations_remain_isolated_between_workspaces(chat_context):
    session, workspace, owner, second_workspace, second_owner = chat_context
    first = create_conversation(session, workspace, owner)
    second = create_conversation(session, second_workspace, second_owner)

    first_workspace_conversations = list(
        session.scalars(
            select(Conversation).where(
                Conversation.workspace_id == workspace.id
            )
        )
    )

    assert first_workspace_conversations == [first]
    assert second not in first_workspace_conversations


def test_deleting_conversation_cascades_its_messages_only(chat_context):
    session, workspace, owner, _, _ = chat_context
    deleted_conversation = create_conversation(session, workspace, owner)
    retained_conversation = create_conversation(session, workspace, owner)
    deleted_message = create_message(
        session,
        deleted_conversation,
        "assistant",
        "Delete me",
    )
    retained_message = create_message(
        session,
        retained_conversation,
        "assistant",
        "Keep me",
    )
    deleted_message_id = deleted_message.id
    retained_message_id = retained_message.id

    session.delete(deleted_conversation)
    session.commit()

    assert session.get(ChatMessage, deleted_message_id) is None
    assert session.get(ChatMessage, retained_message_id) is retained_message
    assert session.get(Conversation, retained_conversation.id) is retained_conversation


def test_deleting_workspace_cascades_conversations_and_messages(chat_context):
    session, workspace, owner, second_workspace, second_owner = chat_context
    deleted_conversation = create_conversation(session, workspace, owner)
    retained_conversation = create_conversation(
        session,
        second_workspace,
        second_owner,
    )
    deleted_message = create_message(
        session,
        deleted_conversation,
        "assistant",
    )
    retained_message = create_message(
        session,
        retained_conversation,
        "assistant",
    )
    deleted_conversation_id = deleted_conversation.id
    deleted_message_id = deleted_message.id

    session.delete(workspace)
    session.commit()

    assert session.get(Conversation, deleted_conversation_id) is None
    assert session.get(ChatMessage, deleted_message_id) is None
    assert session.get(Conversation, retained_conversation.id) is retained_conversation
    assert session.get(ChatMessage, retained_message.id) is retained_message
