from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from src.models import User, Workspace, WorkspaceSystemPrompt
from src.workspace_service import get_workspace_membership


MAX_SYSTEM_PROMPT_LENGTH = 20_000


class SystemPromptServiceError(Exception):
    """Base error for Workspace System Prompt operations."""


class SystemPromptWorkspaceNotFoundError(SystemPromptServiceError):
    """Raised when the target Workspace does not exist."""


class SystemPromptUserNotFoundError(SystemPromptServiceError):
    """Raised when the requesting user does not exist."""


class SystemPromptMembershipRequiredError(SystemPromptServiceError):
    """Raised when the requesting user is not a Workspace member."""


class SystemPromptOwnerPermissionRequiredError(SystemPromptServiceError):
    """Raised when a System Prompt write requires an Owner."""


class SystemPromptContentRequiredError(SystemPromptServiceError):
    """Raised when System Prompt content is blank or invalid."""


class SystemPromptContentTooLongError(SystemPromptServiceError):
    """Raised when System Prompt content exceeds the maximum length."""


def get_workspace_system_prompt(
    session: Session,
    workspace_id: int,
    requesting_user_id: int,
) -> WorkspaceSystemPrompt | None:
    """Return a Workspace prompt after validating current membership."""
    if session.get(Workspace, workspace_id) is None:
        raise SystemPromptWorkspaceNotFoundError(
            "Workspace does not exist."
        )

    if session.get(User, requesting_user_id) is None:
        raise SystemPromptUserNotFoundError(
            "Requesting user does not exist."
        )

    # 服务层按当前数据库状态重新验证成员关系，不信任页面角色信息。
    membership = get_workspace_membership(
        session,
        workspace_id,
        requesting_user_id,
    )
    if membership is None:
        raise SystemPromptMembershipRequiredError(
            "Workspace membership is required."
        )

    statement = select(WorkspaceSystemPrompt).where(
        WorkspaceSystemPrompt.workspace_id == workspace_id
    )
    return session.scalar(statement)


def set_workspace_system_prompt(
    session: Session,
    workspace_id: int,
    requesting_user_id: int,
    content,
) -> WorkspaceSystemPrompt:
    """Create or update a Workspace prompt for an authorized Owner."""
    if session.get(Workspace, workspace_id) is None:
        raise SystemPromptWorkspaceNotFoundError(
            "Workspace does not exist."
        )

    if session.get(User, requesting_user_id) is None:
        raise SystemPromptUserNotFoundError(
            "Requesting user does not exist."
        )

    membership = get_workspace_membership(
        session,
        workspace_id,
        requesting_user_id,
    )
    if membership is None:
        raise SystemPromptMembershipRequiredError(
            "Workspace membership is required."
        )
    if membership.role != "owner":
        raise SystemPromptOwnerPermissionRequiredError(
            "Workspace Owner permission is required."
        )

    if not isinstance(content, str) or not content.strip():
        raise SystemPromptContentRequiredError(
            "System Prompt content is required."
        )
    normalized_content = content.strip()
    if len(normalized_content) > MAX_SYSTEM_PROMPT_LENGTH:
        raise SystemPromptContentTooLongError(
            "System Prompt content exceeds the maximum length."
        )

    statement = select(WorkspaceSystemPrompt).where(
        WorkspaceSystemPrompt.workspace_id == workspace_id
    )
    prompt = session.scalar(statement)

    try:
        if prompt is None:
            prompt = WorkspaceSystemPrompt(
                workspace_id=workspace_id,
                content=normalized_content,
                updated_by_user_id=requesting_user_id,
            )
            session.add(prompt)
        else:
            prompt.content = normalized_content
            prompt.updated_by_user_id = requesting_user_id

        session.commit()
        session.refresh(prompt)
        return prompt
    except SQLAlchemyError:
        session.rollback()
        raise


def clear_workspace_system_prompt(
    session: Session,
    workspace_id: int,
    requesting_user_id: int,
) -> bool:
    """Delete a Workspace prompt for an authorized Owner."""
    if session.get(Workspace, workspace_id) is None:
        raise SystemPromptWorkspaceNotFoundError(
            "Workspace does not exist."
        )

    if session.get(User, requesting_user_id) is None:
        raise SystemPromptUserNotFoundError(
            "Requesting user does not exist."
        )

    membership = get_workspace_membership(
        session,
        workspace_id,
        requesting_user_id,
    )
    if membership is None:
        raise SystemPromptMembershipRequiredError(
            "Workspace membership is required."
        )
    if membership.role != "owner":
        raise SystemPromptOwnerPermissionRequiredError(
            "Workspace Owner permission is required."
        )

    try:
        statement = select(WorkspaceSystemPrompt).where(
            WorkspaceSystemPrompt.workspace_id == workspace_id
        )
        prompt = session.scalar(statement)
        if prompt is None:
            return False

        session.delete(prompt)
        session.commit()
        return True
    except SQLAlchemyError:
        session.rollback()
        raise
