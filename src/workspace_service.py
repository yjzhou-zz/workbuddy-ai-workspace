from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from src.models import User, Workspace, WorkspaceMember


class WorkspaceServiceError(Exception):
    """Workspace 服务的基础业务异常。"""


class InvalidWorkspaceNameError(WorkspaceServiceError):
    """Workspace 名称无效。"""


class UserNotFoundError(WorkspaceServiceError):
    """指定用户不存在。"""


class WorkspaceAccessError(WorkspaceServiceError):
    """Workspace 不存在或用户无权访问。"""


class WorkspaceNotFoundError(WorkspaceServiceError):
    """指定 Workspace 不存在。"""


class MembershipRequiredError(WorkspaceServiceError):
    """操作要求用户是 Workspace 成员。"""


class OwnerPermissionRequiredError(WorkspaceServiceError):
    """操作要求 Workspace Owner 权限。"""


class MemberAlreadyExistsError(WorkspaceServiceError):
    """用户已经加入 Workspace。"""


def create_workspace(
    session: Session,
    name: str,
    creator_user_id: int,
) -> Workspace:
    normalized_name = name.strip()
    if not normalized_name:
        session.rollback()
        raise InvalidWorkspaceNameError("Workspace 名称不能为空。")

    try:
        creator = session.get(User, creator_user_id)
        if creator is None:
            raise UserNotFoundError("创建者用户不存在。")

        workspace = Workspace(name=normalized_name, creator=creator)
        workspace.memberships.append(
            WorkspaceMember(user=creator, role="owner")
        )
        session.add(workspace)
        session.commit()
        session.refresh(workspace)
        return workspace
    except Exception:
        session.rollback()
        raise


def list_users(session: Session) -> list[User]:
    statement = select(User).order_by(User.id)
    return list(session.scalars(statement))


def list_workspaces_for_user(
    session: Session,
    user_id: int,
) -> list[Workspace]:
    statement = (
        select(Workspace)
        .join(WorkspaceMember)
        .where(WorkspaceMember.user_id == user_id)
        .order_by(Workspace.created_at, Workspace.id)
    )
    return list(session.scalars(statement))


def get_workspace_for_user(
    session: Session,
    workspace_id: int,
    user_id: int,
) -> Workspace:
    statement = (
        select(Workspace)
        .join(WorkspaceMember)
        .where(
            Workspace.id == workspace_id,
            WorkspaceMember.user_id == user_id,
        )
    )
    workspace = session.scalar(statement)
    if workspace is None:
        raise WorkspaceAccessError("Workspace 不存在或用户无权访问。")
    return workspace


def get_workspace_membership(
    session: Session,
    workspace_id: int,
    user_id: int,
) -> WorkspaceMember | None:
    statement = select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == workspace_id,
        WorkspaceMember.user_id == user_id,
    )
    return session.scalar(statement)


def list_workspace_members(
    session: Session,
    workspace_id: int,
    requesting_user_id: int,
) -> list[WorkspaceMember]:
    workspace = session.get(Workspace, workspace_id)
    if workspace is None:
        raise WorkspaceNotFoundError("Workspace 不存在。")

    requesting_membership = get_workspace_membership(
        session, workspace_id, requesting_user_id
    )
    if requesting_membership is None:
        raise MembershipRequiredError("只有 Workspace 成员可以查看成员列表。")

    statement = (
        select(WorkspaceMember)
        .options(joinedload(WorkspaceMember.user))
        .where(WorkspaceMember.workspace_id == workspace_id)
        .order_by(WorkspaceMember.joined_at, WorkspaceMember.user_id)
    )
    return list(session.scalars(statement))


def add_workspace_member(
    session: Session,
    workspace_id: int,
    owner_user_id: int,
    new_user_id: int,
) -> WorkspaceMember:
    try:
        workspace = session.get(Workspace, workspace_id)
        if workspace is None:
            raise WorkspaceNotFoundError("Workspace 不存在。")

        owner_membership = get_workspace_membership(
            session, workspace_id, owner_user_id
        )
        if owner_membership is None:
            raise MembershipRequiredError("操作者不是该 Workspace 的成员。")
        if owner_membership.role != "owner":
            raise OwnerPermissionRequiredError("只有 Owner 可以添加成员。")

        new_user = session.get(User, new_user_id)
        if new_user is None:
            raise UserNotFoundError("待添加用户不存在。")

        existing_membership = get_workspace_membership(
            session, workspace_id, new_user_id
        )
        if existing_membership is not None:
            raise MemberAlreadyExistsError("用户已经加入该 Workspace。")

        membership = WorkspaceMember(
            workspace=workspace,
            user=new_user,
            role="member",
        )
        session.add(membership)
        session.commit()
        session.refresh(membership)
        return membership
    except Exception:
        session.rollback()
        raise