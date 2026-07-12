import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from src.db import SessionLocal
from src.context_budget import ContextBudgetError
from src.document_parser import DocumentParseError
from src.file_service import FileServiceError, list_files_for_workspace
from src.llm_config import LLMConfigError, load_llm_config
from src.llm_service import LLMRequestError, LLMResponseError, LLMService
from src.skill_loader import SkillLoadError
from src.skill_prompt_compiler import SkillPromptCompileError
from src.skill_registry import (
    SkillNotFoundError,
    SkillRegistryError,
    load_default_skill_registry,
)
from src.storage_service import StorageServiceError
from src.workspace_context_builder import (
    WorkspaceContextBuilder,
    WorkspaceContextBudgetExceededError,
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
    """Build Workspace context once and generate one response."""
    registry = registry_loader()
    builder = builder_class(registry)
    result = builder.build_with_diagnostics(
        session=session,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        skill_name=skill_name,
        selected_file_ids=selected_file_ids,
        user_request=user_request,
    )
    llm_service = llm_service_class(config_loader())
    answer = llm_service.generate_text(result.messages)
    return answer, result


def format_context_diagnostics(compiled_skill, budget_report):
    """Return safe display-only values without retaining context text."""
    return {
        "estimated_input": (
            f"{budget_report.total_input_tokens} / "
            f"{budget_report.max_input_tokens}"
        ),
        "remaining_input": str(budget_report.remaining_input_tokens),
        "reserved_output": str(budget_report.reserved_output_tokens),
        "workspace_prompt": str(budget_report.workspace_prompt_tokens),
        "compiled_skill": str(budget_report.skill_tokens),
        "selected_files": str(budget_report.file_tokens),
        "user_request": str(budget_report.user_request_tokens),
        "original_skill": str(compiled_skill.original_tokens),
        "runtime_skill": str(compiled_skill.compiled_tokens),
        "saved_tokens": str(compiled_skill.saved_tokens),
        "runtime_ratio": f"{compiled_skill.compression_ratio:.1%}",
        "saved_percentage": f"{1 - compiled_skill.compression_ratio:.1%}",
        "included_sections": ", ".join(compiled_skill.included_sections),
    }


def format_budget_violation(violation):
    """Format one safe budget violation without context content."""
    labels = {
        "workspace_prompt": "Workspace Prompt",
        "skill": "Compiled Skill",
        "files": "Files",
        "user_request": "User Request",
        "total_input": "Total input",
    }
    label = labels.get(violation.component, violation.component)
    return f"{label}: {violation.used_tokens} / {violation.limit_tokens} tokens"


def show_context_diagnostics(compiled_skill, budget_report):
    """Render safe numeric context and Skill compilation diagnostics."""
    values = format_context_diagnostics(compiled_skill, budget_report)
    with st.expander("Context Usage"):
        st.write(f'Estimated input: {values["estimated_input"]}')
        st.write(f'Remaining: {values["remaining_input"]}')
        st.write(f'Reserved output: {values["reserved_output"]}')
        st.write(f'Workspace Prompt: {values["workspace_prompt"]} tokens')
        st.write(f'Compiled Skill: {values["compiled_skill"]} tokens')
        st.write(f'Selected Files: {values["selected_files"]} tokens')
        st.write(f'User Request: {values["user_request"]} tokens')
        st.write(f'Original Skill: {values["original_skill"]} tokens')
        st.write(f'Runtime Skill: {values["runtime_skill"]} tokens')
        st.write(f'Saved: {values["saved_tokens"]} tokens')
        st.write(f'Runtime ratio: {values["runtime_ratio"]}')
        st.write(f'Saved percentage: {values["saved_percentage"]}')
        st.write(f'Included sections: {values["included_sections"]}')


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
                    generated_text, context_result = generate_ai_response(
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
        except SkillPromptCompileError:
            st.error("The selected Skill could not be prepared.")
        except WorkspaceContextBudgetExceededError as error:
            st.error(
                "The selected context exceeds the configured token budget. "
                "Reduce the number of selected files or shorten the request, "
                "then try again."
            )
            with st.expander("Context Usage"):
                st.write(
                    "Estimated input: "
                    f"{error.report.total_input_tokens} / "
                    f"{error.report.max_input_tokens}"
                )
                st.write(
                    f"Remaining: {error.report.remaining_input_tokens}"
                )
                st.write(
                    f"Reserved output: {error.report.reserved_output_tokens}"
                )
                for violation in error.report.violations:
                    st.write(format_budget_violation(violation))
        except ContextBudgetError:
            st.error("The context budget could not be evaluated.")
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
            show_context_diagnostics(
                context_result.compiled_skill,
                context_result.budget_report,
            )
