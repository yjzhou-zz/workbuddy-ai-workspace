import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database, seed_demo_users
from src.models import User, Workspace, WorkspaceMember


@pytest.fixture
def database_engine(tmp_path):
    database_path = tmp_path / "test_team_workspace.db"
    engine = create_engine_for_url(f"sqlite:///{database_path.as_posix()}")
    initialize_database(engine)
    yield engine
    engine.dispose()


def test_initialize_database_creates_required_tables(database_engine):
    table_names = set(inspect(database_engine).get_table_names())

    assert {"users", "workspaces", "workspace_members"} <= table_names


def test_seed_demo_users_creates_expected_users(database_engine):
    with Session(database_engine) as session:
        seed_demo_users(session)
        display_names = set(session.scalars(select(User.display_name)))

    assert display_names == {"张三", "李四"}


def test_seed_demo_users_is_idempotent(database_engine):
    with Session(database_engine) as session:
        seed_demo_users(session)
        seed_demo_users(session)
        users = session.scalars(select(User)).all()

    assert len(users) == 2


def test_workspace_member_pair_cannot_be_duplicated(database_engine):
    with Session(database_engine) as session:
        user = User(display_name="测试用户")
        workspace = Workspace(name="测试空间", creator=user)
        session.add_all([user, workspace])
        session.flush()
        session.add(
            WorkspaceMember(
                workspace_id=workspace.id,
                user_id=user.id,
                role="owner",
            )
        )
        session.commit()

        session.add(
            WorkspaceMember(
                workspace_id=workspace.id,
                user_id=user.id,
                role="member",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_workspace_member_role_rejects_invalid_value(database_engine):
    with Session(database_engine) as session:
        user = User(display_name="测试用户")
        workspace = Workspace(name="测试空间", creator=user)
        session.add_all([user, workspace])
        session.flush()
        session.add(
            WorkspaceMember(
                workspace_id=workspace.id,
                user_id=user.id,
                role="admin",
            )
        )

        with pytest.raises(IntegrityError):
            session.commit()
