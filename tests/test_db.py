import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database, seed_demo_users
from src.models import SharedFile, User, Workspace, WorkspaceMember


@pytest.fixture
def database_engine(tmp_path):
    database_path = tmp_path / "test_team_workspace.db"
    engine = create_engine_for_url(f"sqlite:///{database_path.as_posix()}")
    initialize_database(engine)
    yield engine
    engine.dispose()


def test_sqlite_foreign_keys_are_enabled(database_engine):
    with database_engine.connect() as connection:
        foreign_keys_enabled = connection.exec_driver_sql(
            "PRAGMA foreign_keys"
        ).scalar_one()

    assert foreign_keys_enabled == 1


def test_initialize_database_creates_required_tables(database_engine):
    table_names = set(inspect(database_engine).get_table_names())

    assert {
        "users",
        "workspaces",
        "workspace_members",
        "shared_files",
        "workspace_system_prompts",
    } <= table_names


def create_shared_file(session, workspace, uploader):
    shared_file = SharedFile(
        workspace=workspace,
        uploader=uploader,
        original_filename="需求说明.md",
        stored_filename="stored-name.md",
        relative_path="files/stored-name.md",
        size_bytes=128,
    )
    session.add(shared_file)
    session.commit()
    return shared_file


def test_workspace_member_can_be_shared_file_uploader(database_engine):
    with Session(database_engine) as session:
        user = User(display_name="测试成员")
        workspace = Workspace(name="测试空间", creator=user)
        workspace.memberships.append(
            WorkspaceMember(user=user, role="owner")
        )
        session.add(workspace)
        session.commit()

        shared_file = create_shared_file(session, workspace, user)

        assert shared_file.id is not None


def test_shared_file_saves_workspace_and_uploader_ids(database_engine):
    with Session(database_engine) as session:
        user = User(display_name="上传者")
        workspace = Workspace(name="文件空间", creator=user)
        session.add(workspace)
        session.commit()

        shared_file = create_shared_file(session, workspace, user)

        assert shared_file.workspace_id == workspace.id
        assert shared_file.uploaded_by_user_id == user.id


def test_deleting_workspace_cascades_shared_file_metadata(database_engine):
    with Session(database_engine) as session:
        user = User(display_name="上传者")
        workspace = Workspace(name="文件空间", creator=user)
        session.add(workspace)
        session.commit()
        shared_file = create_shared_file(session, workspace, user)
        shared_file_id = shared_file.id

        session.delete(workspace)
        session.commit()

        assert session.get(SharedFile, shared_file_id) is None


def test_shared_file_rejects_unknown_workspace(database_engine):
    with Session(database_engine) as session:
        user = User(display_name="上传者")
        session.add(user)
        session.commit()
        session.add(
            SharedFile(
                workspace_id=999,
                uploader=user,
                original_filename="需求说明.md",
                stored_filename="stored-name.md",
                relative_path="files/stored-name.md",
                size_bytes=128,
            )
        )

        with pytest.raises(IntegrityError):
            session.commit()


def test_shared_file_rejects_unknown_uploader(database_engine):
    with Session(database_engine) as session:
        owner = User(display_name="创建者")
        workspace = Workspace(name="文件空间", creator=owner)
        session.add(workspace)
        session.commit()
        session.add(
            SharedFile(
                workspace=workspace,
                uploaded_by_user_id=999,
                original_filename="需求说明.md",
                stored_filename="stored-name.md",
                relative_path="files/stored-name.md",
                size_bytes=128,
            )
        )

        with pytest.raises(IntegrityError):
            session.commit()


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
