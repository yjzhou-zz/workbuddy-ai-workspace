"""Workspace-scoped AI Artifact services."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models import Artifact, ChatMessage, Conversation
from src.workspace_service import get_workspace_for_user


ALLOWED_ARTIFACT_TYPES = frozenset(
    {"markdown", "summary", "report", "code"}
)
MAX_ARTIFACT_TITLE_LENGTH = 200


class ArtifactServiceError(Exception):
    """Base error for Workspace Artifact operations."""


class InvalidArtifactInputError(ArtifactServiceError, ValueError):
    """Raised when Artifact title or type input is invalid."""


class ArtifactNotFoundError(ArtifactServiceError, LookupError):
    """Raised when an Artifact is absent from the target Workspace."""


class InvalidArtifactSourceError(ArtifactServiceError, LookupError):
    """Raised when the source is absent, unsafe, or not an assistant message."""


def create_artifact_from_assistant_message(
    session: Session,
    workspace_id: int,
    actor_user_id: int,
    source_message_id: int,
    title: str,
    artifact_type: str = "markdown",
) -> Artifact:
    """Create an Artifact from one verified Workspace assistant message."""
    workspace = get_workspace_for_user(session, workspace_id, actor_user_id)
    normalized_title = _normalize_title(title)
    normalized_type = _normalize_artifact_type(artifact_type)

    source_statement = (
        select(ChatMessage)
        .join(
            Conversation,
            Conversation.id == ChatMessage.conversation_id,
        )
        .where(
            ChatMessage.id == source_message_id,
            ChatMessage.role == "assistant",
            Conversation.workspace_id == workspace_id,
        )
    )
    source_message = session.scalar(source_statement)
    if source_message is None:
        raise InvalidArtifactSourceError(
            "Artifact source is unavailable in the target Workspace."
        )
    if not isinstance(source_message.content, str) or not (
        source_message.content.strip()
    ):
        raise InvalidArtifactSourceError(
            "Artifact source message has no usable content."
        )

    try:
        artifact = Artifact(
            workspace=workspace,
            created_by_user_id=actor_user_id,
            source_conversation_id=source_message.conversation_id,
            source_message=source_message,
            title=normalized_title,
            artifact_type=normalized_type,
            content=source_message.content,
        )
        session.add(artifact)
        session.commit()
        session.refresh(artifact)
        return artifact
    except Exception:
        session.rollback()
        raise


def list_workspace_artifacts(
    session: Session,
    workspace_id: int,
    actor_user_id: int,
) -> list[Artifact]:
    """List only Artifacts from the authorized Workspace."""
    get_workspace_for_user(session, workspace_id, actor_user_id)
    statement = (
        select(Artifact)
        .where(Artifact.workspace_id == workspace_id)
        .order_by(Artifact.updated_at.desc(), Artifact.id.desc())
    )
    return list(session.scalars(statement))


def get_workspace_artifact(
    session: Session,
    workspace_id: int,
    artifact_id: int,
    actor_user_id: int,
) -> Artifact:
    """Return one Artifact after membership and Workspace scope checks."""
    get_workspace_for_user(session, workspace_id, actor_user_id)
    statement = select(Artifact).where(
        Artifact.id == artifact_id,
        Artifact.workspace_id == workspace_id,
    )
    artifact = session.scalar(statement)
    if artifact is None:
        raise ArtifactNotFoundError(
            "Artifact does not exist in the target Workspace."
        )
    return artifact


def _normalize_title(title: str) -> str:
    if not isinstance(title, str):
        raise InvalidArtifactInputError("title must be a non-empty string")
    normalized_title = title.strip()
    if not normalized_title:
        raise InvalidArtifactInputError("title must be a non-empty string")
    if len(normalized_title) > MAX_ARTIFACT_TITLE_LENGTH:
        raise InvalidArtifactInputError(
            "title must not exceed 200 characters"
        )
    return normalized_title


def _normalize_artifact_type(artifact_type: str) -> str:
    if not isinstance(artifact_type, str):
        raise InvalidArtifactInputError("artifact_type must be a string")
    normalized_type = artifact_type.strip().lower()
    if normalized_type not in ALLOWED_ARTIFACT_TYPES:
        raise InvalidArtifactInputError("artifact_type is not supported")
    return normalized_type
