import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from src.artifact_service import (
    ArtifactNotFoundError,
    ArtifactServiceError,
    InvalidArtifactInputError,
    InvalidArtifactSourceError,
    create_artifact_from_assistant_message,
)
from src.chat_service import (
    ChatServiceError,
    ConversationNotFoundError,
    append_assistant_message,
    append_user_message,
    create_conversation,
    get_workspace_conversation,
    list_conversation_messages,
    list_workspace_conversations,
)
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


CONVERSATION_STATE_KEY = "ai_workspace_conversation_id"
CONVERSATION_SELECTOR_KEY = "ai_workspace_conversation_selector"
ARTIFACT_SOURCE_STATE_KEY = "ai_workspace_artifact_source_message_id"
BLOCKED_MESSAGE = (
    "The selected context exceeds the configured token budget. "
    "Reduce the number of selected files or shorten the request, then try again."
)
FAILED_MESSAGE = "The AI request could not be completed. Please try again."


def format_conversation_label(conversation_id: int, title: str | None) -> str:
    """Return a stable label without loading Conversation messages."""
    normalized_title = title.strip() if isinstance(title, str) else ""
    display_title = normalized_title or "Untitled conversation"
    return f"{display_title} · #{conversation_id}"


def clear_conversation_selection() -> None:
    """Enter blank new-conversation state without creating database rows."""
    st.session_state.pop(CONVERSATION_STATE_KEY, None)
    st.session_state.pop(CONVERSATION_SELECTOR_KEY, None)
    st.session_state.pop(ARTIFACT_SOURCE_STATE_KEY, None)


def select_artifact_source(message_id: int) -> None:
    """Store only the selected database ChatMessage identifier."""
    if isinstance(message_id, bool) or not isinstance(message_id, int):
        st.session_state.pop(ARTIFACT_SOURCE_STATE_KEY, None)
        return
    st.session_state[ARTIFACT_SOURCE_STATE_KEY] = message_id


def clear_artifact_source() -> None:
    """Close the Artifact form without changing chat data."""
    st.session_state.pop(ARTIFACT_SOURCE_STATE_KEY, None)


def save_message_as_artifact(
    session,
    workspace_id,
    actor_user_id,
    source_message_id,
    title,
    artifact_type,
    artifact_creator=create_artifact_from_assistant_message,
):
    """Save one verified assistant message without accepting its content."""
    return artifact_creator(
        session,
        workspace_id,
        actor_user_id,
        source_message_id,
        title,
        artifact_type,
    )


def message_rows_from_records(messages):
    """Detach display-only message values from ORM records."""
    return [
        {
            "id": int(message.id),
            "role": message.role,
            "content": message.content,
            "status": message.status,
        }
        for message in messages
    ]


def collect_artifact_source_message_ids(message_rows):
    """Return valid database IDs for successful assistant messages only."""
    source_ids = set()
    for message_row in message_rows:
        message_id = message_row.get("id")
        if (
            isinstance(message_id, int)
            and not isinstance(message_id, bool)
            and message_row.get("role") == "assistant"
            and message_row.get("status") == "success"
        ):
            source_ids.add(message_id)
    return source_ids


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


def build_safe_chat_metadata(context_result, model=None, context_status="success"):
    """Build JSON-safe diagnostics without prompt or message content."""
    report = context_result.budget_report
    compiled = context_result.compiled_skill
    metadata = {
        "input_tokens": report.total_input_tokens,
        "max_input_tokens": report.max_input_tokens,
        "remaining_input_tokens": report.remaining_input_tokens,
        "reserved_output_tokens": report.reserved_output_tokens,
        "context_status": context_status,
        "workspace_prompt_tokens": report.workspace_prompt_tokens,
        "skill_tokens": report.skill_tokens,
        "files_tokens": report.file_tokens,
        "user_request_tokens": report.user_request_tokens,
        "skill_original_tokens": compiled.original_tokens,
        "skill_compiled_tokens": compiled.compiled_tokens,
        "skill_saved_tokens": compiled.saved_tokens,
    }
    if isinstance(model, str) and model:
        metadata["model"] = model
    return metadata


def build_blocked_metadata(report):
    """Build a safe budget-only summary when context construction is blocked."""
    return {
        "input_tokens": report.total_input_tokens,
        "max_input_tokens": report.max_input_tokens,
        "remaining_input_tokens": report.remaining_input_tokens,
        "reserved_output_tokens": report.reserved_output_tokens,
        "context_status": "blocked",
        "workspace_prompt_tokens": report.workspace_prompt_tokens,
        "skill_tokens": report.skill_tokens,
        "files_tokens": report.file_tokens,
        "user_request_tokens": report.user_request_tokens,
    }


def submit_chat_turn(
    session,
    workspace_id,
    actor_user_id,
    conversation_id,
    skill_name,
    selected_file_ids,
    user_request,
    registry_loader=load_default_skill_registry,
    builder_class=WorkspaceContextBuilder,
    config_loader=load_llm_config,
    llm_service_class=LLMService,
    create_conversation_fn=create_conversation,
    get_conversation_fn=get_workspace_conversation,
    append_user_fn=append_user_message,
    append_assistant_fn=append_assistant_message,
    list_messages_fn=list_conversation_messages,
    budget_error_class=WorkspaceContextBudgetExceededError,
):
    """Persist one user turn and its assistant outcome in strict order."""
    if conversation_id is None:
        conversation = create_conversation_fn(
            session, workspace_id, actor_user_id, title=None
        )
    else:
        conversation = get_conversation_fn(
            session, workspace_id, conversation_id, actor_user_id
        )
    conversation_id = conversation.id
    append_user_fn(
        session,
        workspace_id,
        conversation_id,
        actor_user_id,
        user_request,
    )

    context_result = None
    error = None
    status = "success"
    try:
        registry = registry_loader()
        builder = builder_class(registry)
        context_result = builder.build_with_diagnostics(
            session=session,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            skill_name=skill_name,
            selected_file_ids=selected_file_ids,
            user_request=user_request,
        )
        config = config_loader()
        llm_service = llm_service_class(config)
        answer = llm_service.generate_text(context_result.messages)
        metadata = build_safe_chat_metadata(
            context_result,
            model=getattr(config, "model", None),
            context_status="within_budget",
        )
    except budget_error_class as caught_error:
        status = "blocked"
        error = caught_error
        answer = BLOCKED_MESSAGE
        metadata = build_blocked_metadata(caught_error.report)
    except Exception as caught_error:
        status = "failed"
        error = caught_error
        answer = FAILED_MESSAGE
        metadata = None

    append_assistant_fn(
        session,
        workspace_id,
        conversation_id,
        actor_user_id,
        answer,
        status=status,
        metadata=metadata,
    )
    messages = list_messages_fn(
        session, workspace_id, conversation_id, actor_user_id
    )
    return {
        "conversation_id": conversation_id,
        "status": status,
        "error": error,
        "context_result": context_result,
        "messages": messages,
    }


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

current_conversation_id = st.session_state.get(CONVERSATION_STATE_KEY)
if isinstance(current_conversation_id, bool) or not isinstance(
    current_conversation_id,
    int,
):
    st.session_state.pop(CONVERSATION_STATE_KEY, None)
    current_conversation_id = None

message_rows = []
conversation_rows = []
selector_conversation_id = None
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
        conversations = list_workspace_conversations(
            session,
            current_workspace_id,
            current_user_id,
        )
        conversation_rows = [
            {
                "id": conversation.id,
                "title": conversation.title,
            }
            for conversation in conversations
        ]
        conversation_ids = {row["id"] for row in conversation_rows}
        selector_conversation_id = st.session_state.get(
            CONVERSATION_SELECTOR_KEY
        )
        if (
            isinstance(selector_conversation_id, bool)
            or not isinstance(selector_conversation_id, int)
            or selector_conversation_id not in conversation_ids
        ):
            st.session_state.pop(CONVERSATION_SELECTOR_KEY, None)
            selector_conversation_id = None
        if (
            selector_conversation_id is not None
            and selector_conversation_id != current_conversation_id
        ):
            current_conversation_id = selector_conversation_id
            st.session_state[CONVERSATION_STATE_KEY] = (
                current_conversation_id
            )
        if (
            current_conversation_id is not None
            and current_conversation_id not in conversation_ids
        ):
            st.session_state.pop(CONVERSATION_STATE_KEY, None)
            st.session_state.pop(CONVERSATION_SELECTOR_KEY, None)
            current_conversation_id = None
        if current_conversation_id is not None:
            try:
                get_workspace_conversation(
                    session,
                    current_workspace_id,
                    current_conversation_id,
                    current_user_id,
                )
                stored_messages = list_conversation_messages(
                    session,
                    current_workspace_id,
                    current_conversation_id,
                    current_user_id,
                )
            except (ConversationNotFoundError, ChatServiceError):
                st.session_state.pop(CONVERSATION_STATE_KEY, None)
                current_conversation_id = None
            else:
                message_rows = message_rows_from_records(stored_messages)
except (WorkspaceServiceError, FileServiceError):
    st.session_state["current_workspace_id"] = None
    st.session_state.pop(CONVERSATION_STATE_KEY, None)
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

st.markdown("### Conversations")
st.button(
    "New conversation",
    on_click=clear_conversation_selection,
)
conversation_labels = {
    row["id"]: format_conversation_label(row["id"], row["title"])
    for row in conversation_rows
}
if not conversation_labels:
    st.info("No conversation history yet. Start with a new question.")
else:
    if (
        current_conversation_id is not None
        and selector_conversation_id is None
    ):
        st.session_state[CONVERSATION_SELECTOR_KEY] = current_conversation_id
    selected_conversation_id = st.selectbox(
        "Conversation history",
        options=list(conversation_labels),
        index=(
            list(conversation_labels).index(current_conversation_id)
            if current_conversation_id in conversation_labels
            else None
        ),
        format_func=conversation_labels.__getitem__,
        key=CONVERSATION_SELECTOR_KEY,
        placeholder="Select a conversation",
    )
    if (
        selected_conversation_id is not None
        and selected_conversation_id != current_conversation_id
    ):
        try:
            with SessionLocal() as conversation_session:
                get_workspace_conversation(
                    conversation_session,
                    current_workspace_id,
                    selected_conversation_id,
                    current_user_id,
                )
                selected_messages = list_conversation_messages(
                    conversation_session,
                    current_workspace_id,
                    selected_conversation_id,
                    current_user_id,
                )
                message_rows = message_rows_from_records(selected_messages)
        except (ConversationNotFoundError, ChatServiceError):
            st.session_state.pop(CONVERSATION_STATE_KEY, None)
            st.session_state.pop(CONVERSATION_SELECTOR_KEY, None)
            current_conversation_id = None
            message_rows = []
            st.error("The selected conversation is unavailable.")
        except WorkspaceServiceError:
            st.session_state.pop(CONVERSATION_STATE_KEY, None)
            st.session_state.pop(CONVERSATION_SELECTOR_KEY, None)
            current_conversation_id = None
            message_rows = []
            st.error("The selected conversation is unavailable.")
        else:
            current_conversation_id = selected_conversation_id
            st.session_state[CONVERSATION_STATE_KEY] = (
                selected_conversation_id
            )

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
context_result = None
budget_error = None
if generate_submitted:
    if not user_request.strip():
        st.warning("Current Task cannot be blank.")
    else:
        try:
            with st.spinner("Generating AI response..."):
                with SessionLocal() as session:
                    turn_result = submit_chat_turn(
                        session=session,
                        workspace_id=current_workspace_id,
                        actor_user_id=current_user_id,
                        conversation_id=current_conversation_id,
                        skill_name=selected_skill_name,
                        selected_file_ids=selected_file_ids,
                        user_request=user_request,
                    )
                    current_conversation_id = turn_result["conversation_id"]
                    st.session_state[CONVERSATION_STATE_KEY] = (
                        current_conversation_id
                    )
                    message_rows = message_rows_from_records(
                        turn_result["messages"]
                    )
                    context_result = turn_result["context_result"]
                    if turn_result["status"] == "blocked":
                        budget_error = turn_result["error"]
                    elif turn_result["status"] == "failed":
                        raise turn_result["error"]
        except (WorkspaceServiceError, FileServiceError):
            st.session_state["current_workspace_id"] = None
            st.session_state.pop(CONVERSATION_STATE_KEY, None)
            st.error(
                "Workspace access was denied or a selected file is unavailable."
            )
        except (SkillRegistryError, SkillLoadError, SkillNotFoundError):
            st.error("The selected Skill is unavailable.")
        except SkillPromptCompileError:
            st.error("The selected Skill could not be prepared.")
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
        except ChatServiceError:
            st.error("The chat history could not be saved.")
        else:
            if budget_error is not None:
                st.error(BLOCKED_MESSAGE)
                with st.expander("Context Usage"):
                    st.write(
                        "Estimated input: "
                        f"{budget_error.report.total_input_tokens} / "
                        f"{budget_error.report.max_input_tokens}"
                    )
                    for violation in budget_error.report.violations:
                        st.write(format_budget_violation(violation))
            elif context_result is not None:
                show_context_diagnostics(
                    context_result.compiled_skill,
                    context_result.budget_report,
                )

pending_artifact_message_id = st.session_state.get(
    ARTIFACT_SOURCE_STATE_KEY
)
artifact_source_ids = collect_artifact_source_message_ids(message_rows)
if (
    isinstance(pending_artifact_message_id, bool)
    or not isinstance(pending_artifact_message_id, int)
    or pending_artifact_message_id not in artifact_source_ids
):
    st.session_state.pop(ARTIFACT_SOURCE_STATE_KEY, None)
    pending_artifact_message_id = None

for message_row in message_rows:
    with st.chat_message(message_row["role"]):
        if message_row["status"] in {"blocked", "failed"}:
            st.caption(f'Status: {message_row["status"]}')
        st.write(message_row["content"])
        message_id = message_row.get("id")
        if message_id in artifact_source_ids:
            st.button(
                "Save as Artifact",
                key=f"open_artifact_form_{message_id}",
                on_click=select_artifact_source,
                args=(message_id,),
            )
            if pending_artifact_message_id == message_id:
                with st.form(f"artifact_form_{message_id}"):
                    artifact_title = st.text_input(
                        "Title",
                        key=f"artifact_title_{message_id}",
                    )
                    artifact_type = st.selectbox(
                        "Type",
                        options=["markdown", "summary", "report", "code"],
                        index=0,
                        key=f"artifact_type_{message_id}",
                    )
                    save_artifact = st.form_submit_button("Save")
                    cancel_artifact = st.form_submit_button("Cancel")

                if cancel_artifact:
                    clear_artifact_source()
                    st.rerun()
                if save_artifact:
                    try:
                        with SessionLocal() as artifact_session:
                            saved_artifact = save_message_as_artifact(
                                artifact_session,
                                current_workspace_id,
                                current_user_id,
                                message_id,
                                artifact_title,
                                artifact_type,
                            )
                    except (
                        InvalidArtifactInputError,
                        InvalidArtifactSourceError,
                        ArtifactNotFoundError,
                    ):
                        st.error("The Artifact could not be saved.")
                    except (WorkspaceServiceError, ArtifactServiceError):
                        st.error("The Artifact could not be saved.")
                    except SQLAlchemyError:
                        st.error("The Artifact could not be saved.")
                    else:
                        clear_artifact_source()
                        st.success(f'Artifact “{saved_artifact.title}” saved.')
