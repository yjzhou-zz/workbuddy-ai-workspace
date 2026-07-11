import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from src.db import SessionLocal
from src.system_prompt_service import (
    SystemPromptContentRequiredError,
    SystemPromptMembershipRequiredError,
    SystemPromptOwnerPermissionRequiredError,
    SystemPromptServiceError,
    SystemPromptUserNotFoundError,
    SystemPromptWorkspaceNotFoundError,
    get_workspace_system_prompt,
    set_workspace_system_prompt,
)
from src.workspace_service import (
    WorkspaceServiceError,
    get_workspace_for_user,
    get_workspace_membership,
)


st.title("System Prompt")

current_user_id = st.session_state.get("current_user_id")
if current_user_id is None:
    st.info("Please select a user on the Workspaces page first.")
    st.stop()

current_workspace_id = st.session_state.get("current_workspace_id")
if current_workspace_id is None:
    st.info("Please select a Workspace on the Workspaces page first.")
    st.stop()

try:
    with SessionLocal() as session:
        current_workspace = get_workspace_for_user(
            session,
            current_workspace_id,
            current_user_id,
        )
        current_membership = get_workspace_membership(
            session,
            workspace_id=current_workspace_id,
            user_id=current_user_id,
        )
        if current_membership is None:
            st.session_state["current_workspace_id"] = None
            st.error(
                "The selected Workspace is unavailable or access was denied."
            )
            st.stop()

        prompt = get_workspace_system_prompt(
            session,
            workspace_id=current_workspace_id,
            requesting_user_id=current_user_id,
        )

        # Session 关闭前只提取页面展示需要的普通值。
        workspace_name = current_workspace.name
        current_role = current_membership.role
        prompt_content = prompt.content if prompt is not None else None
except (WorkspaceServiceError, SystemPromptServiceError):
    st.session_state["current_workspace_id"] = None
    st.error("The selected Workspace is unavailable or access was denied.")
    st.stop()
except SQLAlchemyError:
    st.error("The shared System Prompt could not be loaded. Please try again.")
    st.stop()

st.subheader(workspace_name)
st.caption(f"Current role: {current_role}")

if prompt_content is None:
    st.info("No shared System Prompt has been configured for this workspace.")
else:
    st.code(prompt_content, language=None)

if current_role == "owner":
    st.divider()
    st.subheader("Edit System Prompt")
    edited_content = st.text_area(
        "Shared System Prompt",
        value=prompt_content or "",
        key=f"system_prompt_editor_{current_workspace_id}",
        height=240,
    )

    if st.button(
        "Save Changes",
        key=f"save_system_prompt_{current_workspace_id}",
        type="primary",
    ):
        try:
            with SessionLocal() as save_session:
                set_workspace_system_prompt(
                    save_session,
                    workspace_id=current_workspace_id,
                    requesting_user_id=current_user_id,
                    content=edited_content,
                )
        except SystemPromptContentRequiredError:
            st.warning(
                "System Prompt content cannot be blank. "
                "Use the clear action when it becomes available."
            )
        except SystemPromptOwnerPermissionRequiredError:
            st.error(
                "Owner permission is required to modify the shared "
                "System Prompt."
            )
        except (
            SystemPromptMembershipRequiredError,
            SystemPromptUserNotFoundError,
            SystemPromptWorkspaceNotFoundError,
        ):
            st.session_state["current_workspace_id"] = None
            st.error(
                "The selected Workspace is unavailable or access was denied."
            )
            st.stop()
        except SystemPromptServiceError:
            st.error("The shared System Prompt could not be saved.")
        except SQLAlchemyError:
            st.error(
                "The shared System Prompt could not be saved. "
                "Please try again."
            )
        else:
            st.success("The shared System Prompt was saved.")
            st.rerun()
