import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database
from src.models import User, Workspace, WorkspaceMember, WorkspaceSystemPrompt
from src.system_prompt_service import (
    MAX_SYSTEM_PROMPT_LENGTH,
    SystemPromptContentTooLongError,
    SystemPromptMembershipRequiredError,
    SystemPromptContentRequiredError,
    SystemPromptOwnerPermissionRequiredError,
    SystemPromptUserNotFoundError,
    SystemPromptWorkspaceNotFoundError,
    clear_workspace_system_prompt,
    get_workspace_system_prompt,
    set_workspace_system_prompt,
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


def test_owner_can_create_workspace_system_prompt(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context

    result = set_workspace_system_prompt(
        session,
        workspace.id,
        owner.id,
        "  Owner-created prompt  ",
    )

    assert result.workspace_id == workspace.id
    assert result.content == "Owner-created prompt"
    assert result.updated_by_user_id == owner.id
    assert session.get(WorkspaceSystemPrompt, workspace.id) is result


def test_owner_updates_existing_prompt_without_creating_second_record(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context
    original = create_prompt(session, workspace, owner, "Original prompt")

    result = set_workspace_system_prompt(
        session,
        workspace.id,
        owner.id,
        "Updated prompt",
    )

    prompt_count = session.scalar(
        select(func.count()).select_from(WorkspaceSystemPrompt)
    )
    assert result is original
    assert result.content == "Updated prompt"
    assert prompt_count == 1


def test_prompt_update_records_new_owner_as_updated_by(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context
    second_owner = User(display_name="Second System Prompt Owner")
    workspace.memberships.append(
        WorkspaceMember(user=second_owner, role="owner")
    )
    session.add(second_owner)
    session.commit()
    create_prompt(session, workspace, owner, "Original owner prompt")

    result = set_workspace_system_prompt(
        session,
        workspace.id,
        second_owner.id,
        "Second owner prompt",
    )

    assert result.updated_by_user_id == second_owner.id
    assert result.updated_by is second_owner


def test_member_cannot_update_prompt_and_original_content_is_unchanged(
    session,
    workspace_context,
):
    workspace, owner, member, _ = workspace_context
    create_prompt(session, workspace, owner, "Protected prompt")

    with pytest.raises(SystemPromptOwnerPermissionRequiredError):
        set_workspace_system_prompt(
            session,
            workspace.id,
            member.id,
            "Unauthorized update",
        )

    stored_prompt = session.get(WorkspaceSystemPrompt, workspace.id)
    assert stored_prompt.content == "Protected prompt"
    assert stored_prompt.updated_by_user_id == owner.id


def test_non_member_cannot_set_workspace_system_prompt(
    session,
    workspace_context,
):
    workspace, _, _, non_member = workspace_context

    with pytest.raises(SystemPromptMembershipRequiredError):
        set_workspace_system_prompt(
            session,
            workspace.id,
            non_member.id,
            "Unauthorized prompt",
        )

    assert session.get(WorkspaceSystemPrompt, workspace.id) is None


@pytest.mark.parametrize("content", ["", "   ", "\t\n"])
def test_blank_system_prompt_content_is_rejected(
    session,
    workspace_context,
    content,
):
    workspace, owner, _, _ = workspace_context

    with pytest.raises(SystemPromptContentRequiredError):
        set_workspace_system_prompt(
            session,
            workspace.id,
            owner.id,
            content,
        )

    assert session.get(WorkspaceSystemPrompt, workspace.id) is None


def test_unknown_user_cannot_set_workspace_system_prompt(
    session,
    workspace_context,
):
    workspace, _, _, _ = workspace_context

    with pytest.raises(SystemPromptUserNotFoundError):
        set_workspace_system_prompt(
            session,
            workspace.id,
            999999,
            "Prompt content",
        )


def test_unknown_workspace_cannot_set_system_prompt(
    session,
    workspace_context,
):
    _, owner, _, _ = workspace_context

    with pytest.raises(SystemPromptWorkspaceNotFoundError):
        set_workspace_system_prompt(
            session,
            999999,
            owner.id,
            "Prompt content",
        )


def test_setting_prompt_does_not_affect_other_workspace(
    session,
    workspace_context,
):
    workspace_a, owner, _, _ = workspace_context
    workspace_b = Workspace(name="Independent Prompt Workspace", creator=owner)
    workspace_b.memberships.append(
        WorkspaceMember(user=owner, role="owner")
    )
    session.add(workspace_b)
    session.commit()
    create_prompt(session, workspace_a, owner, "Workspace A prompt")
    create_prompt(session, workspace_b, owner, "Workspace B prompt")

    set_workspace_system_prompt(
        session,
        workspace_a.id,
        owner.id,
        "Updated Workspace A prompt",
    )

    prompt_a = session.get(WorkspaceSystemPrompt, workspace_a.id)
    prompt_b = session.get(WorkspaceSystemPrompt, workspace_b.id)
    assert prompt_a.content == "Updated Workspace A prompt"
    assert prompt_b.content == "Workspace B prompt"


def test_owner_clears_existing_workspace_system_prompt(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context
    create_prompt(session, workspace, owner)

    result = clear_workspace_system_prompt(
        session,
        workspace.id,
        owner.id,
    )

    assert result is True
    assert session.get(WorkspaceSystemPrompt, workspace.id) is None


def test_cleared_workspace_system_prompt_query_returns_none(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context
    create_prompt(session, workspace, owner)
    clear_workspace_system_prompt(session, workspace.id, owner.id)

    result = get_workspace_system_prompt(session, workspace.id, owner.id)

    assert result is None


def test_clearing_unconfigured_workspace_system_prompt_returns_false(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context

    result = clear_workspace_system_prompt(
        session,
        workspace.id,
        owner.id,
    )

    assert result is False
    assert session.get(WorkspaceSystemPrompt, workspace.id) is None


def test_member_cannot_clear_workspace_system_prompt(
    session,
    workspace_context,
):
    workspace, owner, member, _ = workspace_context
    prompt = create_prompt(session, workspace, owner, "Retained prompt")

    with pytest.raises(SystemPromptOwnerPermissionRequiredError):
        clear_workspace_system_prompt(session, workspace.id, member.id)

    assert session.get(WorkspaceSystemPrompt, workspace.id) is prompt
    assert prompt.content == "Retained prompt"


def test_non_member_cannot_clear_workspace_system_prompt(
    session,
    workspace_context,
):
    workspace, owner, _, non_member = workspace_context
    prompt = create_prompt(session, workspace, owner, "Retained prompt")

    with pytest.raises(SystemPromptMembershipRequiredError):
        clear_workspace_system_prompt(
            session,
            workspace.id,
            non_member.id,
        )

    assert session.get(WorkspaceSystemPrompt, workspace.id) is prompt


def test_unknown_user_cannot_clear_workspace_system_prompt(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context
    prompt = create_prompt(session, workspace, owner)

    with pytest.raises(SystemPromptUserNotFoundError):
        clear_workspace_system_prompt(session, workspace.id, 999999)

    assert session.get(WorkspaceSystemPrompt, workspace.id) is prompt


def test_unknown_workspace_cannot_clear_system_prompt(
    session,
    workspace_context,
):
    _, owner, _, _ = workspace_context

    with pytest.raises(SystemPromptWorkspaceNotFoundError):
        clear_workspace_system_prompt(session, 999999, owner.id)


def test_clearing_prompt_does_not_affect_other_workspace(
    session,
    workspace_context,
):
    workspace_a, owner, _, _ = workspace_context
    workspace_b = Workspace(name="Clear-independent Workspace", creator=owner)
    workspace_b.memberships.append(
        WorkspaceMember(user=owner, role="owner")
    )
    session.add(workspace_b)
    session.commit()
    create_prompt(session, workspace_a, owner, "Workspace A prompt")
    prompt_b = create_prompt(session, workspace_b, owner, "Workspace B prompt")

    result = clear_workspace_system_prompt(
        session,
        workspace_a.id,
        owner.id,
    )

    assert result is True
    assert session.get(WorkspaceSystemPrompt, workspace_a.id) is None
    assert session.get(WorkspaceSystemPrompt, workspace_b.id) is prompt_b
    assert prompt_b.content == "Workspace B prompt"


def test_system_prompt_at_maximum_length_can_be_created(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context
    content = "x" * MAX_SYSTEM_PROMPT_LENGTH

    result = set_workspace_system_prompt(
        session,
        workspace.id,
        owner.id,
        content,
    )

    assert result.content == content
    assert len(result.content) == MAX_SYSTEM_PROMPT_LENGTH


def test_system_prompt_over_maximum_length_is_rejected_and_session_usable(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context
    content = "x" * (MAX_SYSTEM_PROMPT_LENGTH + 1)

    with pytest.raises(SystemPromptContentTooLongError):
        set_workspace_system_prompt(
            session,
            workspace.id,
            owner.id,
            content,
        )

    assert session.get(Workspace, workspace.id) is workspace
    assert session.get(WorkspaceSystemPrompt, workspace.id) is None


def test_overlong_update_preserves_prompt_content_and_updated_by(
    session,
    workspace_context,
):
    workspace, owner, _, _ = workspace_context
    second_owner = User(display_name="Length Limit Second Owner")
    workspace.memberships.append(
        WorkspaceMember(user=second_owner, role="owner")
    )
    session.add(second_owner)
    session.commit()
    prompt = create_prompt(session, workspace, owner, "Original content")

    with pytest.raises(SystemPromptContentTooLongError):
        set_workspace_system_prompt(
            session,
            workspace.id,
            second_owner.id,
            "x" * (MAX_SYSTEM_PROMPT_LENGTH + 1),
        )

    session.refresh(prompt)
    assert prompt.content == "Original content"
    assert prompt.updated_by_user_id == owner.id


def test_overlong_prompt_rejection_does_not_affect_other_workspace(
    session,
    workspace_context,
):
    workspace_a, owner, _, _ = workspace_context
    workspace_b = Workspace(name="Length-isolated Workspace", creator=owner)
    workspace_b.memberships.append(
        WorkspaceMember(user=owner, role="owner")
    )
    session.add(workspace_b)
    session.commit()
    prompt_a = create_prompt(session, workspace_a, owner, "Workspace A prompt")
    prompt_b = create_prompt(session, workspace_b, owner, "Workspace B prompt")

    with pytest.raises(SystemPromptContentTooLongError):
        set_workspace_system_prompt(
            session,
            workspace_a.id,
            owner.id,
            "x" * (MAX_SYSTEM_PROMPT_LENGTH + 1),
        )

    session.refresh(prompt_a)
    session.refresh(prompt_b)
    assert prompt_a.content == "Workspace A prompt"
    assert prompt_b.content == "Workspace B prompt"
