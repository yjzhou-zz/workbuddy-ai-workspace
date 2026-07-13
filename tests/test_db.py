import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database, seed_demo_users
from src.models import (
    SharedFile,
    User,
    Workspace,
    WorkspaceMember,
    WorkspaceSystemPrompt,
)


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

    assert display_names == {
        "张三",
        "李四",
        "Carol Li",
        "David Zhang",
        "Emma Liu",
    }


def test_seed_demo_users_is_idempotent(database_engine):
    with Session(database_engine) as session:
        seed_demo_users(session)
        seed_demo_users(session)
        users = session.scalars(select(User)).all()

    assert len(users) == 5


def test_seed_demo_users_completes_existing_database_without_changes(
    database_engine,
):
    with Session(database_engine) as session:
        first_user = User(display_name="张三")
        second_user = User(display_name="李四")
        session.add_all([first_user, second_user])
        session.commit()
        original_users = {
            user.display_name: (user.id, user.created_at)
            for user in (first_user, second_user)
        }

        seed_demo_users(session)
        users = list(session.scalars(select(User).order_by(User.id)))

    assert len(users) == 5
    assert {
        user.display_name: (user.id, user.created_at)
        for user in users[:2]
    } == original_users
    assert [user.display_name for user in users[2:]] == [
        "Carol Li",
        "David Zhang",
        "Emma Liu",
    ]


def test_seed_demo_users_does_not_add_workspace_memberships(database_engine):
    with Session(database_engine) as session:
        owner = User(display_name="张三")
        workspace = Workspace(name="Existing Workspace", creator=owner)
        workspace.memberships.append(
            WorkspaceMember(user=owner, role="owner")
        )
        session.add(workspace)
        session.commit()
        workspace_id = workspace.id
        owner_id = owner.id

        seed_demo_users(session)

        membership_user_ids = set(
            session.scalars(
                select(WorkspaceMember.user_id).where(
                    WorkspaceMember.workspace_id == workspace_id
                )
            )
        )
        new_user_ids = set(
            session.scalars(
                select(User.id).where(
                    User.display_name.in_(
                        ("Carol Li", "David Zhang", "Emma Liu")
                    )
                )
            )
        )

    assert membership_user_ids == {owner_id}
    assert membership_user_ids.isdisjoint(new_user_ids)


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


def test_workspace_system_prompt_relationships_and_persistence(
    database_engine,
):
    with Session(database_engine) as session:
        creator = User(display_name="Prompt Workspace Creator")
        updated_by_user = User(display_name="Prompt Editor")
        workspace = Workspace(name="Prompt Workspace", creator=creator)
        workspace_without_prompt = Workspace(
            name="Workspace Without Prompt",
            creator=creator,
        )
        session.add_all(
            [
                workspace,
                workspace_without_prompt,
                updated_by_user,
            ]
        )
        session.flush()

        prompt = WorkspaceSystemPrompt(
            workspace_id=workspace.id,
            content="Answer with concise, evidence-based guidance.",
            updated_by_user_id=updated_by_user.id,
        )
        session.add(prompt)
        session.commit()

        workspace_id = workspace.id
        workspace_without_prompt_id = workspace_without_prompt.id
        updated_by_user_id = updated_by_user.id
        session.expunge_all()

        reloaded_workspace = session.get(Workspace, workspace_id)
        reloaded_prompt = session.get(WorkspaceSystemPrompt, workspace_id)
        reloaded_updated_by = session.get(User, updated_by_user_id)
        reloaded_workspace_without_prompt = session.get(
            Workspace,
            workspace_without_prompt_id,
        )

        assert reloaded_prompt is not None
        assert reloaded_prompt.workspace_id == workspace_id
        assert reloaded_prompt.content == (
            "Answer with concise, evidence-based guidance."
        )
        assert reloaded_prompt.updated_by_user_id == updated_by_user_id
        assert reloaded_prompt.created_at is not None
        assert reloaded_prompt.updated_at is not None
        assert reloaded_workspace.system_prompt is reloaded_prompt
        assert reloaded_prompt.workspace is reloaded_workspace
        assert reloaded_prompt.updated_by is reloaded_updated_by
        assert reloaded_prompt in reloaded_updated_by.updated_system_prompts
        assert reloaded_workspace_without_prompt.system_prompt is None


def test_workspace_system_prompt_rejects_duplicate_workspace(
    database_engine,
):
    with Session(database_engine) as session:
        user = User(display_name="Duplicate Prompt User")
        workspace = Workspace(name="Duplicate Prompt Workspace", creator=user)
        session.add(workspace)
        session.flush()
        workspace_id = workspace.id
        user_id = user.id
        session.add(
            WorkspaceSystemPrompt(
                workspace_id=workspace_id,
                content="Original prompt content",
                updated_by_user_id=user_id,
            )
        )
        session.commit()
        session.expunge_all()

        session.add(
            WorkspaceSystemPrompt(
                workspace_id=workspace_id,
                content="Replacement prompt content",
                updated_by_user_id=user_id,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        stored_prompt = session.get(WorkspaceSystemPrompt, workspace_id)
        assert stored_prompt is not None
        assert stored_prompt.content == "Original prompt content"


def test_workspace_system_prompts_are_isolated_by_workspace(
    database_engine,
):
    with Session(database_engine) as session:
        user = User(display_name="Isolated Prompt User")
        workspace_a = Workspace(name="Workspace A", creator=user)
        workspace_b = Workspace(name="Workspace B", creator=user)
        session.add_all([workspace_a, workspace_b])
        session.flush()
        workspace_a_id = workspace_a.id
        workspace_b_id = workspace_b.id
        user_id = user.id
        session.add_all(
            [
                WorkspaceSystemPrompt(
                    workspace_id=workspace_a_id,
                    content="Prompt content for Workspace A",
                    updated_by_user_id=user_id,
                ),
                WorkspaceSystemPrompt(
                    workspace_id=workspace_b_id,
                    content="Prompt content for Workspace B",
                    updated_by_user_id=user_id,
                ),
            ]
        )
        session.commit()
        session.expunge_all()

        reloaded_workspace_a = session.get(Workspace, workspace_a_id)
        reloaded_workspace_b = session.get(Workspace, workspace_b_id)
        prompt_a = session.get(WorkspaceSystemPrompt, workspace_a_id)
        prompt_b = session.get(WorkspaceSystemPrompt, workspace_b_id)

        assert prompt_a is not None
        assert prompt_b is not None
        assert reloaded_workspace_a.system_prompt is prompt_a
        assert reloaded_workspace_b.system_prompt is prompt_b
        assert prompt_a.workspace_id == workspace_a_id
        assert prompt_b.workspace_id == workspace_b_id
        assert prompt_a.content == "Prompt content for Workspace A"
        assert prompt_b.content == "Prompt content for Workspace B"
        assert reloaded_workspace_a.system_prompt is not prompt_b
        assert reloaded_workspace_b.system_prompt is not prompt_a


def test_workspace_system_prompt_requires_existing_workspace(
    database_engine,
):
    with Session(database_engine) as session:
        user = User(display_name="Missing Workspace Prompt User")
        session.add(user)
        session.commit()

        session.add(
            WorkspaceSystemPrompt(
                workspace_id=999999,
                content="Prompt without a Workspace",
                updated_by_user_id=user.id,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        assert session.get(WorkspaceSystemPrompt, 999999) is None


def test_workspace_system_prompt_requires_existing_updated_by_user(
    database_engine,
):
    with Session(database_engine) as session:
        creator = User(display_name="Valid Prompt Workspace Creator")
        workspace = Workspace(name="Valid Prompt Workspace", creator=creator)
        session.add(workspace)
        session.commit()
        workspace_id = workspace.id

        session.add(
            WorkspaceSystemPrompt(
                workspace_id=workspace_id,
                content="Prompt without an editor",
                updated_by_user_id=999999,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        assert session.get(WorkspaceSystemPrompt, workspace_id) is None
        assert session.get(Workspace, workspace_id) is not None


def test_deleting_workspace_cascades_only_its_system_prompt(
    database_engine,
):
    with Session(database_engine) as session:
        user = User(display_name="Cascade Prompt User")
        workspace_a = Workspace(name="Cascade Workspace A", creator=user)
        workspace_b = Workspace(name="Cascade Workspace B", creator=user)
        session.add_all([workspace_a, workspace_b])
        session.flush()
        user_id = user.id
        workspace_a_id = workspace_a.id
        workspace_b_id = workspace_b.id
        session.add_all(
            [
                WorkspaceSystemPrompt(
                    workspace_id=workspace_a_id,
                    content="Prompt removed with Workspace A",
                    updated_by_user_id=user_id,
                ),
                WorkspaceSystemPrompt(
                    workspace_id=workspace_b_id,
                    content="Prompt retained for Workspace B",
                    updated_by_user_id=user_id,
                ),
            ]
        )
        session.commit()
        session.expunge_all()

        workspace_to_delete = session.get(Workspace, workspace_a_id)
        session.delete(workspace_to_delete)
        session.commit()
        session.expunge_all()

        assert session.get(Workspace, workspace_a_id) is None
        assert session.get(WorkspaceSystemPrompt, workspace_a_id) is None
        assert session.get(Workspace, workspace_b_id) is not None
        retained_prompt = session.get(
            WorkspaceSystemPrompt,
            workspace_b_id,
        )
        assert retained_prompt is not None
        assert retained_prompt.workspace_id == workspace_b_id
        assert retained_prompt.content == "Prompt retained for Workspace B"
        assert session.get(User, user_id) is not None


def test_workspace_system_prompt_timestamps_when_content_is_updated(
    database_engine,
):
    with Session(database_engine) as session:
        user = User(display_name="Timestamp Prompt User")
        workspace = Workspace(name="Timestamp Prompt Workspace", creator=user)
        session.add(workspace)
        session.flush()
        prompt = WorkspaceSystemPrompt(
            workspace_id=workspace.id,
            content="Initial prompt content",
            updated_by_user_id=user.id,
        )
        session.add(prompt)
        session.commit()
        session.refresh(prompt)

        initial_created_at = prompt.created_at
        initial_updated_at = prompt.updated_at
        workspace_id = prompt.workspace_id
        updated_by_user_id = prompt.updated_by_user_id

        prompt.content = "Updated prompt content"
        session.commit()
        session.refresh(prompt)

        assert prompt.content == "Updated prompt content"
        assert prompt.created_at == initial_created_at
        assert prompt.updated_at >= initial_updated_at
        assert prompt.workspace_id == workspace_id
        assert prompt.updated_by_user_id == updated_by_user_id
