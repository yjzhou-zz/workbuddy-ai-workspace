from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models import User, Workspace, WorkspaceSystemPrompt
from src.workspace_service import get_workspace_membership


class SystemPromptServiceError(Exception):
    """Base error for Workspace System Prompt operations."""


class SystemPromptWorkspaceNotFoundError(SystemPromptServiceError):
    """Raised when the target Workspace does not exist."""


class SystemPromptUserNotFoundError(SystemPromptServiceError):
    """Raised when the requesting user does not exist."""


class SystemPromptMembershipRequiredError(SystemPromptServiceError):
    """Raised when the requesting user is not a Workspace member."""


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
