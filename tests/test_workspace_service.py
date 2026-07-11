import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database
from src.models import User, Workspace, WorkspaceMember
from src.workspace_service import (
    InvalidWorkspaceNameError,
    MemberAlreadyExistsError,
    MembershipRequiredError,
    OwnerPermissionRequiredError,
    UserNotFoundError,
    WorkspaceAccessError,
    add_workspace_member,
    create_workspace,
    get_workspace_for_user,
    get_workspace_membership,
    list_users,
    list_workspace_members,
    list_workspaces_for_user,
)


@pytest.fixture
def session(tmp_path):
    database_path = tmp_path / "test_workspace_service.db"
    engine = create_engine_for_url(f"sqlite:///{database_path.as_posix()}")
    initialize_database(engine)
    with Session(engine) as database_session:
        yield database_session
    engine.dispose()


def create_user(session: Session, display_name: str) -> User:
    user = User(display_name=display_name)
    session.add(user)
    session.commit()
    return user


def test_create_workspace_succeeds(session):
    creator = create_user(session, "张三")

    workspace = create_workspace(session, "产品团队", creator.id)

    assert workspace.id is not None
    assert session.scalar(select(Workspace).where(Workspace.id == workspace.id))


def test_creator_automatically_becomes_owner(session):
    creator = create_user(session, "张三")

    workspace = create_workspace(session, "产品团队", creator.id)
    membership = get_workspace_membership(session, workspace.id, creator.id)

    assert membership is not None
    assert membership.role == "owner"


def test_workspace_name_is_trimmed(session):
    creator = create_user(session, "张三")

    workspace = create_workspace(session, "  产品团队  ", creator.id)

    assert workspace.name == "产品团队"


def test_blank_workspace_name_is_rejected(session):
    creator = create_user(session, "张三")

    with pytest.raises(InvalidWorkspaceNameError):
        create_workspace(session, "   ", creator.id)

    assert session.scalar(select(Workspace)) is None


def test_unknown_creator_is_rejected(session):
    with pytest.raises(UserNotFoundError):
        create_workspace(session, "产品团队", 999)

    assert session.scalar(select(Workspace)) is None


def test_creator_sees_workspace_in_own_list(session):
    creator = create_user(session, "张三")
    workspace = create_workspace(session, "产品团队", creator.id)

    workspaces = list_workspaces_for_user(session, creator.id)

    assert [item.id for item in workspaces] == [workspace.id]


def test_non_member_cannot_see_workspace_in_list(session):
    creator = create_user(session, "张三")
    other_user = create_user(session, "李四")
    create_workspace(session, "产品团队", creator.id)

    assert list_workspaces_for_user(session, other_user.id) == []


def test_non_member_cannot_get_workspace_by_id(session):
    creator = create_user(session, "张三")
    other_user = create_user(session, "李四")
    workspace = create_workspace(session, "产品团队", creator.id)

    with pytest.raises(WorkspaceAccessError):
        get_workspace_for_user(session, workspace.id, other_user.id)


def test_owner_can_get_workspace_by_id(session):
    creator = create_user(session, "张三")
    workspace = create_workspace(session, "产品团队", creator.id)

    result = get_workspace_for_user(session, workspace.id, creator.id)

    assert result.id == workspace.id


def test_user_without_workspaces_gets_empty_list(session):
    user = create_user(session, "李四")

    assert list_workspaces_for_user(session, user.id) == []


def test_owner_can_list_workspace_members(session):
    owner = create_user(session, "张三")
    workspace = create_workspace(session, "产品团队", owner.id)

    members = list_workspace_members(session, workspace.id, owner.id)

    assert members[0].user.display_name == "张三"


def test_new_workspace_member_list_only_contains_owner(session):
    owner = create_user(session, "张三")
    workspace = create_workspace(session, "产品团队", owner.id)

    members = list_workspace_members(session, workspace.id, owner.id)

    assert [(member.user_id, member.role) for member in members] == [
        (owner.id, "owner")
    ]


def test_owner_can_add_li_si(session):
    owner = create_user(session, "张三")
    li_si = create_user(session, "李四")
    workspace = create_workspace(session, "产品团队", owner.id)

    membership = add_workspace_member(
        session, workspace.id, owner.id, li_si.id
    )

    assert membership.user_id == li_si.id


def test_new_workspace_member_has_member_role(session):
    owner = create_user(session, "张三")
    li_si = create_user(session, "李四")
    workspace = create_workspace(session, "产品团队", owner.id)

    membership = add_workspace_member(
        session, workspace.id, owner.id, li_si.id
    )

    assert membership.role == "member"


def test_member_list_contains_owner_and_added_member(session):
    owner = create_user(session, "张三")
    li_si = create_user(session, "李四")
    workspace = create_workspace(session, "产品团队", owner.id)
    add_workspace_member(session, workspace.id, owner.id, li_si.id)

    members = list_workspace_members(session, workspace.id, owner.id)

    assert {member.user.display_name for member in members} == {"张三", "李四"}


def test_added_member_can_list_workspace_members(session):
    owner = create_user(session, "张三")
    li_si = create_user(session, "李四")
    workspace = create_workspace(session, "产品团队", owner.id)
    add_workspace_member(session, workspace.id, owner.id, li_si.id)

    members = list_workspace_members(session, workspace.id, li_si.id)

    assert {member.user_id for member in members} == {owner.id, li_si.id}


def test_non_member_cannot_list_workspace_members(session):
    owner = create_user(session, "张三")
    non_member = create_user(session, "李四")
    workspace = create_workspace(session, "产品团队", owner.id)

    with pytest.raises(MembershipRequiredError):
        list_workspace_members(session, workspace.id, non_member.id)


def test_member_cannot_add_another_member(session):
    owner = create_user(session, "张三")
    member = create_user(session, "李四")
    candidate = create_user(session, "王五")
    workspace = create_workspace(session, "产品团队", owner.id)
    add_workspace_member(session, workspace.id, owner.id, member.id)

    with pytest.raises(OwnerPermissionRequiredError):
        add_workspace_member(
            session, workspace.id, member.id, candidate.id
        )


def test_non_member_cannot_add_member(session):
    owner = create_user(session, "张三")
    non_member = create_user(session, "李四")
    candidate = create_user(session, "王五")
    workspace = create_workspace(session, "产品团队", owner.id)

    with pytest.raises(MembershipRequiredError):
        add_workspace_member(
            session, workspace.id, non_member.id, candidate.id
        )


def test_duplicate_member_is_rejected(session):
    owner = create_user(session, "张三")
    member = create_user(session, "李四")
    workspace = create_workspace(session, "产品团队", owner.id)
    add_workspace_member(session, workspace.id, owner.id, member.id)

    with pytest.raises(MemberAlreadyExistsError):
        add_workspace_member(session, workspace.id, owner.id, member.id)


def test_unknown_user_cannot_be_added(session):
    owner = create_user(session, "张三")
    workspace = create_workspace(session, "产品团队", owner.id)

    with pytest.raises(UserNotFoundError):
        add_workspace_member(session, workspace.id, owner.id, 999)


def test_workspace_member_lists_are_isolated(session):
    first_owner = create_user(session, "张三")
    second_owner = create_user(session, "李四")
    first_member = create_user(session, "王五")
    second_member = create_user(session, "赵六")
    first_workspace = create_workspace(session, "产品团队", first_owner.id)
    second_workspace = create_workspace(session, "设计团队", second_owner.id)
    add_workspace_member(
        session, first_workspace.id, first_owner.id, first_member.id
    )
    add_workspace_member(
        session, second_workspace.id, second_owner.id, second_member.id
    )

    first_members = list_workspace_members(
        session, first_workspace.id, first_owner.id
    )

    assert {member.user_id for member in first_members} == {
        first_owner.id,
        first_member.id,
    }

def test_list_users_returns_zhang_san_and_li_si(session):
    create_user(session, "张三")
    create_user(session, "李四")

    users = list_users(session)

    assert [user.display_name for user in users] == ["张三", "李四"]


def test_list_users_orders_by_user_id(session):
    second_user = User(id=20, display_name="李四")
    first_user = User(id=10, display_name="张三")
    session.add_all([second_user, first_user])
    session.commit()

    users = list_users(session)

    assert [user.id for user in users] == [10, 20]


def test_list_users_returns_empty_list_when_no_users(session):
    assert list_users(session) == []