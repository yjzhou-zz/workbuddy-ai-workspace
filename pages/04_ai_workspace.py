import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from src.db import SessionLocal
from src.file_service import FileServiceError, list_files_for_workspace
from src.skill_registry import SkillRegistryError, load_default_skill_registry
from src.workspace_service import WorkspaceServiceError, get_workspace_for_user


st.title("AI Workspace")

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
        # 业务边界：页面展示任何 Workspace 内容前重新验证当前成员关系。
        current_workspace = get_workspace_for_user(
            session,
            current_workspace_id,
            current_user_id,
        )
        shared_files = list_files_for_workspace(
            session,
            current_workspace_id,
            current_user_id,
        )
        workspace_name = current_workspace.name
        file_names = {
            shared_file.id: shared_file.original_filename
            for shared_file in shared_files
        }
except (WorkspaceServiceError, FileServiceError):
    st.session_state["current_workspace_id"] = None
    st.error("The selected Workspace is unavailable or access was denied.")
    st.stop()
except SQLAlchemyError:
    st.error("The AI Workspace could not be loaded. Please try again.")
    st.stop()

try:
    skill_registry = load_default_skill_registry()
    skills = skill_registry.list_skills()
except SkillRegistryError:
    st.error("Skills could not be loaded.")
    st.stop()

skill_names = {skill.name: skill.description for skill in skills}

st.subheader("Current Workspace")
st.write(workspace_name)

selected_skill_name = st.selectbox(
    "Skill",
    options=list(skill_names),
    format_func=lambda name: f"{name} — {skill_names[name]}",
)
selected_file_ids = st.multiselect(
    "Shared Files",
    options=list(file_names),
    format_func=file_names.__getitem__,
)
user_request = st.text_area("Current Task", height=180)
generate_submitted = st.button("Generate", type="primary")

st.subheader("Result")
if generate_submitted:
    if not user_request.strip():
        st.warning("Current Task cannot be blank.")
    else:
        # 下一阶段再将局部选择值接入 AI 生成流程。
        del selected_skill_name, selected_file_ids
        st.info("AI generation will be connected in the next step.")
