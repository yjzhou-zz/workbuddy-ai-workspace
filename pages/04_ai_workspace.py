import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from src.db import SessionLocal
from src.document_parser import DocumentParseError
from src.file_service import FileServiceError, list_files_for_workspace
from src.llm_config import LLMConfigError, load_llm_config
from src.llm_service import LLMRequestError, LLMResponseError, LLMService
from src.skill_loader import SkillLoadError
from src.skill_registry import (
    SkillNotFoundError,
    SkillRegistryError,
    load_default_skill_registry,
)
from src.storage_service import StorageServiceError
from src.workspace_context_builder import (
    WorkspaceContextBuilder,
    WorkspaceContextBuilderError,
)
from src.workspace_service import WorkspaceServiceError, get_workspace_for_user


def generate_ai_response(
    session,
    workspace_id,
    actor_user_id,
    skill_name,
    selected_file_ids,
    user_request,
    registry_loader=load_default_skill_registry,
    builder_class=WorkspaceContextBuilder,
    config_loader=load_llm_config,
    llm_service_class=LLMService,
):
    """Build Workspace messages and generate one response."""
    registry = registry_loader()
    builder = builder_class(registry)
    messages = builder.build_messages(
        session=session,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        skill_name=skill_name,
        selected_file_ids=selected_file_ids,
        user_request=user_request,
    )
    llm_service = llm_service_class(config_loader())
    return llm_service.generate_text(messages)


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
        try:
            with st.spinner("Generating AI response..."):
                with SessionLocal() as session:
                    generated_text = generate_ai_response(
                        session=session,
                        workspace_id=current_workspace_id,
                        actor_user_id=current_user_id,
                        skill_name=selected_skill_name,
                        selected_file_ids=selected_file_ids,
                        user_request=user_request,
                    )
        except (WorkspaceServiceError, FileServiceError):
            st.session_state["current_workspace_id"] = None
            st.error(
                "Workspace access was denied or a selected file is unavailable."
            )
        except (SkillRegistryError, SkillLoadError, SkillNotFoundError):
            st.error("The selected Skill is unavailable.")
        except WorkspaceContextBuilderError:
            st.error("The AI context could not be prepared.")
        except (DocumentParseError, StorageServiceError):
            st.error("A selected file could not be read.")
        except LLMConfigError:
            st.error("AI configuration is unavailable.")
        except LLMRequestError:
            st.error("The AI service could not complete the request.")
        except LLMResponseError:
            st.error("The AI service returned an unusable response.")
        except SQLAlchemyError:
            st.error("The AI request could not be prepared.")
        else:
            st.write(generated_text)
