from datetime import datetime, timezone
import inspect

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.chat_service import (
    ConversationNotFoundError,
    InvalidChatInputError,
    append_assistant_message,
    append_user_message,
    create_conversation,
    get_workspace_conversation,
    list_conversation_messages,
    list_workspace_conversations,
)
from src.db import create_engine_for_url, initialize_database
from src.models import ChatMessage, Conversation, User, Workspace, WorkspaceMember
from src.workspace_service import WorkspaceAccessError


@pytest.fixture
def session(tmp_path):
    database_path = tmp_path / "test_chat_service.db"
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


def message_count(session):
    return session.scalar(select(func.count()).select_from(ChatMessage))


@pytest.mark.parametrize("actor_index", [1, 2])
def test_owner_and_member_create_conversation(
    session, workspace_context, actor_index
):
    workspace, owner, member, _, _, _ = workspace_context
    actor = (workspace, owner, member)[actor_index]

    conversation = create_conversation(
        session, workspace.id, actor.id, "  Planning  "
    )

    assert conversation.workspace_id == workspace.id
    assert conversation.created_by_user_id == actor.id
    assert conversation.title == "Planning"


def test_non_member_cannot_create_and_creator_cannot_be_forged(
    session, workspace_context
):
    workspace, _, _, non_member, _, _ = workspace_context

    with pytest.raises(WorkspaceAccessError):
        create_conversation(session, workspace.id, non_member.id)

    assert list(session.scalars(select(Conversation))) == []
    assert "created_by_user_id" not in inspect.signature(
        create_conversation
    ).parameters


@pytest.mark.parametrize(("title", "expected"), [(None, None), ("   ", None)])
def test_nullable_and_blank_titles_are_saved_as_none(
    session, workspace_context, title, expected
):
    workspace, owner, _, _, _, _ = workspace_context

    conversation = create_conversation(session, workspace.id, owner.id, title)

    assert conversation.title is expected


def test_conversations_are_workspace_isolated(session, workspace_context):
    workspace, owner, _, _, other_workspace, other_owner = workspace_context
    first = create_conversation(session, workspace.id, owner.id, "A")
    second = create_conversation(
        session, other_workspace.id, other_owner.id, "B"
    )

    assert list_workspace_conversations(session, workspace.id, owner.id) == [first]
    assert second not in list_workspace_conversations(
        session, workspace.id, owner.id
    )


@pytest.mark.parametrize("actor_index", [1, 2])
def test_owner_and_member_can_list_conversations(
    session, workspace_context, actor_index
):
    workspace, owner, member, _, _, _ = workspace_context
    actor = (workspace, owner, member)[actor_index]
    conversation = create_conversation(session, workspace.id, owner.id)

    assert list_workspace_conversations(
        session, workspace.id, actor.id
    ) == [conversation]


def test_non_member_cannot_list_and_empty_workspace_returns_empty(
    session, workspace_context
):
    workspace, owner, _, non_member, other_workspace, _ = workspace_context

    with pytest.raises(WorkspaceAccessError):
        list_workspace_conversations(session, workspace.id, non_member.id)

    assert list_workspace_conversations(
        session, other_workspace.id, owner.id
    ) == []


def test_conversation_list_uses_updated_at_then_id_descending(
    session, workspace_context
):
    workspace, owner, _, _, _, _ = workspace_context
    first = create_conversation(session, workspace.id, owner.id, "First")
    second = create_conversation(session, workspace.id, owner.id, "Second")
    old_time = datetime(2000, 1, 1, tzinfo=timezone.utc)
    first.updated_at = old_time
    second.updated_at = old_time
    session.commit()

    assert list_workspace_conversations(
        session, workspace.id, owner.id
    ) == [second, first]


def test_get_conversation_requires_matching_workspace_and_membership(
    session, workspace_context
):
    workspace, owner, _, non_member, other_workspace, _ = workspace_context
    conversation = create_conversation(session, workspace.id, owner.id)

    assert get_workspace_conversation(
        session, workspace.id, conversation.id, owner.id
    ) is conversation
    with pytest.raises(ConversationNotFoundError):
        get_workspace_conversation(
            session, other_workspace.id, conversation.id, owner.id
        )
    with pytest.raises(WorkspaceAccessError):
        get_workspace_conversation(
            session, workspace.id, conversation.id, non_member.id
        )


@pytest.mark.parametrize("actor_index", [1, 2])
def test_owner_and_member_append_user_message(
    session, workspace_context, actor_index
):
    workspace, owner, member, _, _, _ = workspace_context
    actor = (workspace, owner, member)[actor_index]
    conversation = create_conversation(session, workspace.id, owner.id)

    message = append_user_message(
        session,
        workspace.id,
        conversation.id,
        actor.id,
        "  first line\nsecond line  ",
    )

    assert message.role == "user"
    assert message.status == "success"
    assert message.created_by_user_id == actor.id
    assert message.content == "first line\nsecond line"
    assert "created_by_user_id" not in inspect.signature(
        append_user_message
    ).parameters


@pytest.mark.parametrize("content", ["", "   \n", None, 1])
def test_invalid_user_content_creates_nothing(
    session, workspace_context, content
):
    workspace, owner, _, _, _, _ = workspace_context
    conversation = create_conversation(session, workspace.id, owner.id)
    old_time = datetime(2000, 1, 1, tzinfo=timezone.utc)
    conversation.updated_at = old_time
    session.commit()

    with pytest.raises(InvalidChatInputError):
        append_user_message(
            session, workspace.id, conversation.id, owner.id, content
        )

    session.refresh(conversation)
    assert message_count(session) == 0
    assert conversation.updated_at == old_time.replace(tzinfo=None)


def test_user_append_rejects_non_member_and_cross_workspace(
    session, workspace_context
):
    workspace, owner, _, non_member, other_workspace, _ = workspace_context
    conversation = create_conversation(session, workspace.id, owner.id)

    with pytest.raises(WorkspaceAccessError):
        append_user_message(
            session, workspace.id, conversation.id, non_member.id, "No"
        )
    with pytest.raises(ConversationNotFoundError):
        append_user_message(
            session, other_workspace.id, conversation.id, owner.id, "No"
        )
    assert message_count(session) == 0


@pytest.mark.parametrize("actor_index", [1, 2])
@pytest.mark.parametrize("status", ["success", "blocked", "failed"])
def test_owner_and_member_append_assistant_statuses(
    session, workspace_context, actor_index, status
):
    workspace, owner, member, _, _, _ = workspace_context
    actor = (workspace, owner, member)[actor_index]
    conversation = create_conversation(session, workspace.id, owner.id)

    message = append_assistant_message(
        session,
        workspace.id,
        conversation.id,
        actor.id,
        "AI response",
        status=status,
    )

    assert message.role == "assistant"
    assert message.status == status
    assert message.created_by_user_id is None


def test_assistant_metadata_is_copied_and_none_is_allowed(
    session, workspace_context
):
    workspace, owner, _, _, _, _ = workspace_context
    conversation = create_conversation(session, workspace.id, owner.id)
    metadata = {"model": "fake-model", "input_tokens": 20}
    original = metadata.copy()

    message = append_assistant_message(
        session,
        workspace.id,
        conversation.id,
        owner.id,
        "With metadata",
        metadata=metadata,
    )
    without_metadata = append_assistant_message(
        session,
        workspace.id,
        conversation.id,
        owner.id,
        "Without metadata",
    )

    assert message.metadata_json == original
    assert metadata == original
    assert message.metadata_json is not metadata
    assert without_metadata.metadata_json is None


@pytest.mark.parametrize("metadata", [[], "metadata", 1, b"metadata"])
def test_non_mapping_metadata_is_rejected(session, workspace_context, metadata):
    workspace, owner, _, _, _, _ = workspace_context
    conversation = create_conversation(session, workspace.id, owner.id)

    with pytest.raises(InvalidChatInputError, match="JSON object"):
        append_assistant_message(
            session,
            workspace.id,
            conversation.id,
            owner.id,
            "Response",
            metadata=metadata,
        )

    assert message_count(session) == 0


@pytest.mark.parametrize(
    "key",
    [
        "api_key",
        "APIKEY",
        "Authorization",
        "access_token",
        "refresh-token",
        "Password",
        "SECRET",
    ],
)
def test_sensitive_metadata_keys_are_rejected(session, workspace_context, key):
    workspace, owner, _, _, _, _ = workspace_context
    conversation = create_conversation(session, workspace.id, owner.id)

    with pytest.raises(InvalidChatInputError, match="sensitive"):
        append_assistant_message(
            session,
            workspace.id,
            conversation.id,
            owner.id,
            "Response",
            metadata={key: "hidden"},
        )

    assert message_count(session) == 0


def test_invalid_status_and_non_member_create_nothing(
    session, workspace_context
):
    workspace, owner, _, non_member, _, _ = workspace_context
    conversation = create_conversation(session, workspace.id, owner.id)

    with pytest.raises(InvalidChatInputError, match="status"):
        append_assistant_message(
            session,
            workspace.id,
            conversation.id,
            owner.id,
            "Response",
            status="pending",
        )
    with pytest.raises(WorkspaceAccessError):
        append_assistant_message(
            session,
            workspace.id,
            conversation.id,
            non_member.id,
            "Response",
        )
    assert message_count(session) == 0


def test_message_append_updates_conversation_timestamp_for_both_roles(
    session, workspace_context
):
    workspace, owner, _, _, _, _ = workspace_context
    conversation = create_conversation(session, workspace.id, owner.id)
    old_time = datetime(2000, 1, 1, tzinfo=timezone.utc)
    conversation.updated_at = old_time
    session.commit()

    append_user_message(
        session, workspace.id, conversation.id, owner.id, "User"
    )
    session.refresh(conversation)
    user_updated_at = conversation.updated_at
    assert user_updated_at > old_time.replace(tzinfo=None)

    conversation.updated_at = old_time
    session.commit()
    append_assistant_message(
        session, workspace.id, conversation.id, owner.id, "Assistant"
    )
    session.refresh(conversation)
    assert conversation.updated_at > old_time.replace(tzinfo=None)


@pytest.mark.parametrize("actor_index", [1, 2])
def test_owner_and_member_read_messages_in_stable_order(
    session, workspace_context, actor_index
):
    workspace, owner, member, _, _, _ = workspace_context
    actor = (workspace, owner, member)[actor_index]
    conversation = create_conversation(session, workspace.id, owner.id)
    other = create_conversation(session, workspace.id, owner.id)
    first = append_user_message(
        session, workspace.id, conversation.id, owner.id, "First"
    )
    second = append_assistant_message(
        session, workspace.id, conversation.id, owner.id, "Second"
    )
    append_user_message(session, workspace.id, other.id, owner.id, "Other")
    same_time = datetime(2000, 1, 1, tzinfo=timezone.utc)
    first.created_at = same_time
    second.created_at = same_time
    session.commit()

    assert list_conversation_messages(
        session, workspace.id, conversation.id, actor.id
    ) == [first, second]


def test_non_member_cannot_read_and_empty_conversation_is_empty(
    session, workspace_context
):
    workspace, owner, _, non_member, _, _ = workspace_context
    conversation = create_conversation(session, workspace.id, owner.id)

    with pytest.raises(WorkspaceAccessError):
        list_conversation_messages(
            session, workspace.id, conversation.id, non_member.id
        )

    assert list_conversation_messages(
        session, workspace.id, conversation.id, owner.id
    ) == []
