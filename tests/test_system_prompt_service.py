import pytest
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database
from src.models import User, Workspace, WorkspaceMember, WorkspaceSystemPrompt
from src.system_prompt_service import (
    SystemPromptMembershipRequiredError,
    SystemPromptUserNotFoundError,
    SystemPromptWorkspaceNotFoundError,
    get_workspace_system_prompt,
)


@pytest.fixture
def session(tmp_path):
    database_path = tmp_path / "test_system_prompt_service.db"
    engine = create_engine_for_url(f"sqlite:///{database_path.as_posix()}")
    initialize_database(engine)
    with Session(engine) as database_session:
        yield database_session
    engine.dispose()


@pytest.fixture
def workspace_context(session):
    owner = User(display_name="System Prompt Owner")
    member = User(display_name="System Prompt Member")
    non_member = User(display_name="System Prompt Non-member")
    workspace = Workspace(name="System Prompt Workspace", creator=owner)
    workspace.memberships.extend(
        [
            WorkspaceMember(user=owner, role="owner"),
            WorkspaceMember(user=member, role="member"),
        ]
    )
    session.add_all([workspace, non_member])
    session.commit()
    return workspace, owner, member, non_member


def create_prompt(session, workspace, updated_by, content="Shared prompt"):
    prompt = WorkspaceSystemPrompt(
        workspace_id=workspace.id,
        content=content,
        updated_by_user_id=updated_by.id,
    )
    session.add(prompt)
    session.commit()
    return prompt


def test_owner_can_read_existing_workspace_system_prompt(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context
    prompt = create_prompt(session, workspace, owner)

    result = get_workspace_system_prompt(session, workspace.id, owner.id)

    assert result is prompt
    assert result.content == "Shared prompt"


def test_member_can_read_same_workspace_system_prompt(
    session,
    workspace_context,
):
    workspace, owner, member, _ = workspace_context
    prompt = create_prompt(session, workspace, owner)

    result = get_workspace_system_prompt(session, workspace.id, member.id)

    assert result is prompt


def test_unconfigured_workspace_system_prompt_returns_none(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context

    result = get_workspace_system_prompt(session, workspace.id, owner.id)

    assert result is None
    assert workspace.system_prompt is None


def test_non_member_cannot_read_workspace_system_prompt(
    session,
    workspace_context,
):
    workspace, owner, _, non_member = workspace_context
    create_prompt(session, workspace, owner)

    with pytest.raises(SystemPromptMembershipRequiredError):
        get_workspace_system_prompt(session, workspace.id, non_member.id)


def test_unknown_user_cannot_read_workspace_system_prompt(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context
    create_prompt(session, workspace, owner)

    with pytest.raises(SystemPromptUserNotFoundError):
        get_workspace_system_prompt(session, workspace.id, 999999)


def test_unknown_workspace_is_rejected(session, workspace_context):
    _, owner, _, _ = workspace_context

    with pytest.raises(SystemPromptWorkspaceNotFoundError):
        get_workspace_system_prompt(session, 999999, owner.id)


def test_workspace_system_prompt_query_does_not_cross_workspaces(
    session,
    workspace_context,
):
    workspace_a, owner, _, _ = workspace_context
    workspace_b = Workspace(name="Second Prompt Workspace", creator=owner)
    workspace_b.memberships.append(
        WorkspaceMember(user=owner, role="owner")
    )
    session.add(workspace_b)
    session.commit()
    prompt_a = create_prompt(
        session,
        workspace_a,
        owner,
        "Workspace A prompt",
    )
    prompt_b = create_prompt(
        session,
        workspace_b,
        owner,
        "Workspace B prompt",
    )

    result_a = get_workspace_system_prompt(session, workspace_a.id, owner.id)
    result_b = get_workspace_system_prompt(session, workspace_b.id, owner.id)

    assert result_a is prompt_a
    assert result_b is prompt_b
    assert result_a.workspace_id != result_b.workspace_id
