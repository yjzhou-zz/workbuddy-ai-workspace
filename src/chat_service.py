"""Workspace-scoped Conversation and ChatMessage services."""

from collections.abc import Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models import ChatMessage, Conversation, utc_now
from src.workspace_service import get_workspace_for_user


ALLOWED_ASSISTANT_STATUSES = frozenset({"success", "blocked", "failed"})
SENSITIVE_METADATA_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "access_token",
        "refreshtoken",
        "refresh_token",
        "password",
        "secret",
    }
)


class ChatServiceError(Exception):
    """Base error for Workspace chat history operations."""


class InvalidChatInputError(ChatServiceError, ValueError):
    """Raised when Conversation or ChatMessage input is invalid."""


class ConversationNotFoundError(ChatServiceError, LookupError):
    """Raised when a Conversation is absent from the target Workspace."""


def create_conversation(
    session: Session,
    workspace_id: int,
    actor_user_id: int,
    title: str | None = None,
) -> Conversation:
    """Create a Workspace Conversation for the current member."""
    workspace = get_workspace_for_user(session, workspace_id, actor_user_id)
    normalized_title = _normalize_title(title)

    try:
        conversation = Conversation(
            workspace=workspace,
            created_by_user_id=actor_user_id,
            title=normalized_title,
        )
        session.add(conversation)
        session.commit()
        session.refresh(conversation)
        return conversation
    except Exception:
        session.rollback()
        raise


def list_workspace_conversations(
    session: Session,
    workspace_id: int,
    actor_user_id: int,
) -> list[Conversation]:
    """List only Conversations visible in the authorized Workspace."""
    get_workspace_for_user(session, workspace_id, actor_user_id)
    statement = (
        select(Conversation)
        .where(Conversation.workspace_id == workspace_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    )
    return list(session.scalars(statement))


def get_workspace_conversation(
    session: Session,
    workspace_id: int,
    conversation_id: int,
    actor_user_id: int,
) -> Conversation:
    """Return one Conversation after Workspace membership and scope checks."""
    get_workspace_for_user(session, workspace_id, actor_user_id)
    statement = select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.workspace_id == workspace_id,
    )
    conversation = session.scalar(statement)
    if conversation is None:
        raise ConversationNotFoundError(
            "Conversation does not exist in the target Workspace."
        )
    return conversation


def list_conversation_messages(
    session: Session,
    workspace_id: int,
    conversation_id: int,
    actor_user_id: int,
) -> list[ChatMessage]:
    """List one authorized Conversation's messages in stable order."""
    conversation = get_workspace_conversation(
        session,
        workspace_id,
        conversation_id,
        actor_user_id,
    )
    statement = (
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation.id)
        .order_by(ChatMessage.created_at, ChatMessage.id)
    )
    return list(session.scalars(statement))


def append_user_message(
    session: Session,
    workspace_id: int,
    conversation_id: int,
    actor_user_id: int,
    content: str,
) -> ChatMessage:
    """Append an authenticated member's user message."""
    conversation = get_workspace_conversation(
        session,
        workspace_id,
        conversation_id,
        actor_user_id,
    )
    normalized_content = _normalize_content(content)
    return _append_message(
        session,
        conversation,
        role="user",
        content=normalized_content,
        status="success",
        created_by_user_id=actor_user_id,
        metadata_json=None,
    )


def append_assistant_message(
    session: Session,
    workspace_id: int,
    conversation_id: int,
    actor_user_id: int,
    content: str,
    status: str = "success",
    metadata: Mapping | None = None,
) -> ChatMessage:
    """Append an assistant result after current-member authorization."""
    conversation = get_workspace_conversation(
        session,
        workspace_id,
        conversation_id,
        actor_user_id,
    )
    normalized_content = _normalize_content(content)
    if not isinstance(status, str) or status not in ALLOWED_ASSISTANT_STATUSES:
        raise InvalidChatInputError("status must be success, blocked, or failed")
    safe_metadata = _validate_metadata(metadata)
    return _append_message(
        session,
        conversation,
        role="assistant",
        content=normalized_content,
        status=status,
        created_by_user_id=None,
        metadata_json=safe_metadata,
    )


def _append_message(
    session: Session,
    conversation: Conversation,
    *,
    role: str,
    content: str,
    status: str,
    created_by_user_id: int | None,
    metadata_json: dict | None,
) -> ChatMessage:
    try:
        message = ChatMessage(
            conversation=conversation,
            role=role,
            content=content,
            status=status,
            created_by_user_id=created_by_user_id,
            metadata_json=metadata_json,
        )
        conversation.updated_at = utc_now()
        session.add(message)
        session.commit()
        session.refresh(message)
        return message
    except Exception:
        session.rollback()
        raise


def _normalize_title(title: str | None) -> str | None:
    if title is None:
        return None
    if not isinstance(title, str):
        raise InvalidChatInputError("title must be a string or None")
    return title.strip() or None


def _normalize_content(content: str) -> str:
    if not isinstance(content, str):
        raise InvalidChatInputError("content must be a non-empty string")
    normalized_content = content.strip()
    if not normalized_content:
        raise InvalidChatInputError("content must be a non-empty string")
    return normalized_content


def _validate_metadata(metadata: Mapping | None) -> dict | None:
    if metadata is None:
        return None
    if not isinstance(metadata, Mapping):
        raise InvalidChatInputError("metadata must be a JSON object")

    safe_metadata = dict(metadata)
    for key in safe_metadata:
        if not isinstance(key, str):
            raise InvalidChatInputError("metadata keys must be strings")
        normalized_key = key.strip().lower().replace("-", "_")
        compact_key = normalized_key.replace("_", "")
        if (
            normalized_key in SENSITIVE_METADATA_KEYS
            or compact_key in SENSITIVE_METADATA_KEYS
        ):
            raise InvalidChatInputError(
                "metadata contains a sensitive key"
            )
    return safe_metadata
