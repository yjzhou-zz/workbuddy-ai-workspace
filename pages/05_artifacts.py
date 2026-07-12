import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from src.artifact_service import (
    ArtifactNotFoundError,
    ArtifactServiceError,
    get_workspace_artifact,
    list_workspace_artifacts,
)
from src.db import SessionLocal
from src.workspace_service import WorkspaceServiceError, get_workspace_for_user


SELECTED_ARTIFACT_STATE_KEY = "artifacts_selected_artifact_id"


def format_artifact_label(
    artifact_id: int,
    title: str,
    artifact_type: str,
) -> str:
    """Return a stable label from Artifact fields only."""
    return f"{title} · {artifact_type} · #{artifact_id}"


def artifact_detail_from_record(artifact) -> dict:
    """Detach safe detail values before the database Session closes."""
    creator_name = (
        artifact.creator.display_name
        if artifact.creator is not None
        else "Unknown user"
    )
    return {
        "id": artifact.id,
        "title": artifact.title,
        "artifact_type": artifact.artifact_type,
        "content": artifact.content,
        "creator_name": creator_name,
        "created_at": artifact.created_at,
        "updated_at": artifact.updated_at,
        "source_conversation_id": artifact.source_conversation_id,
        "source_message_id": artifact.source_message_id,
    }


def format_source_information(
    source_conversation_id: int | None,
    source_message_id: int | None,
) -> tuple[str, ...]:
    """Return safe source labels without loading source message content."""
    lines = []
    if source_conversation_id is None:
        lines.append("Source conversation is no longer available.")
    else:
        lines.append(f"Source conversation: #{source_conversation_id}")
    if source_message_id is None:
        lines.append("Source message is no longer available.")
    else:
        lines.append(f"Assistant message: #{source_message_id}")
    return tuple(lines)


st.title("Artifacts")

current_user_id = st.session_state.get("current_user_id")
if current_user_id is None:
    st.info("Please select a user on the Workspaces page first.")
    st.stop()

current_workspace_id = st.session_state.get("current_workspace_id")
if current_workspace_id is None:
    st.info("Please select a Workspace on the Workspaces page first.")
    st.stop()

selected_artifact_id = st.session_state.get(SELECTED_ARTIFACT_STATE_KEY)
if isinstance(selected_artifact_id, bool) or not isinstance(
    selected_artifact_id,
    int,
):
    st.session_state.pop(SELECTED_ARTIFACT_STATE_KEY, None)
    selected_artifact_id = None

artifact_rows = []
artifact_detail = None
try:
    with SessionLocal() as session:
        current_workspace = get_workspace_for_user(
            session,
            current_workspace_id,
            current_user_id,
        )
        artifacts = list_workspace_artifacts(
            session,
            current_workspace_id,
            current_user_id,
        )
        workspace_name = current_workspace.name
        artifact_rows = [
            {
                "id": artifact.id,
                "title": artifact.title,
                "artifact_type": artifact.artifact_type,
            }
            for artifact in artifacts
        ]
        artifact_ids = {row["id"] for row in artifact_rows}
        if (
            selected_artifact_id is not None
            and selected_artifact_id not in artifact_ids
        ):
            st.session_state.pop(SELECTED_ARTIFACT_STATE_KEY, None)
            selected_artifact_id = None
        if selected_artifact_id is not None:
            selected_artifact = get_workspace_artifact(
                session,
                current_workspace_id,
                selected_artifact_id,
                current_user_id,
            )
            artifact_detail = artifact_detail_from_record(selected_artifact)
except WorkspaceServiceError:
    st.session_state["current_workspace_id"] = None
    st.session_state.pop(SELECTED_ARTIFACT_STATE_KEY, None)
    st.error("The selected Workspace is unavailable or access was denied.")
    st.stop()
except ArtifactNotFoundError:
    st.session_state.pop(SELECTED_ARTIFACT_STATE_KEY, None)
    st.error("The selected Artifact is unavailable.")
    st.stop()
except ArtifactServiceError:
    st.error("Artifacts could not be loaded for this Workspace.")
    st.stop()
except SQLAlchemyError:
    st.error("Artifacts could not be loaded. Please try again.")
    st.stop()

st.subheader("Current Workspace")
st.write(workspace_name)

if not artifact_rows:
    st.info("No artifacts have been saved in this workspace yet.")
    st.caption(
        "Open AI Workspace and save a successful assistant response as an "
        "Artifact."
    )
    st.stop()

artifact_labels = {
    row["id"]: format_artifact_label(
        row["id"],
        row["title"],
        row["artifact_type"],
    )
    for row in artifact_rows
}
selected_option = st.selectbox(
    "Saved Artifacts",
    options=list(artifact_labels),
    index=(
        list(artifact_labels).index(selected_artifact_id)
        if selected_artifact_id in artifact_labels
        else None
    ),
    format_func=artifact_labels.__getitem__,
    key=SELECTED_ARTIFACT_STATE_KEY,
    placeholder="Select an Artifact",
)

if selected_option is not None and selected_option != selected_artifact_id:
    try:
        with SessionLocal() as detail_session:
            selected_artifact = get_workspace_artifact(
                detail_session,
                current_workspace_id,
                selected_option,
                current_user_id,
            )
            artifact_detail = artifact_detail_from_record(selected_artifact)
    except ArtifactNotFoundError:
        st.session_state.pop(SELECTED_ARTIFACT_STATE_KEY, None)
        st.error("The selected Artifact is unavailable.")
        st.stop()
    except WorkspaceServiceError:
        st.session_state.pop(SELECTED_ARTIFACT_STATE_KEY, None)
        st.error("The selected Artifact is unavailable.")
        st.stop()
    except ArtifactServiceError:
        st.error("The selected Artifact could not be loaded.")
        st.stop()
    except SQLAlchemyError:
        st.error("The selected Artifact could not be loaded.")
        st.stop()

if artifact_detail is None:
    st.info("Select an Artifact to view its content.")
    st.stop()

st.divider()
st.subheader(artifact_detail["title"])
st.write(f'Type: {artifact_detail["artifact_type"]}')
st.write(f'Created by: {artifact_detail["creator_name"]}')
st.write(f'Created at: {artifact_detail["created_at"]}')
st.write(f'Updated at: {artifact_detail["updated_at"]}')

st.markdown("### Source")
for source_line in format_source_information(
    artifact_detail["source_conversation_id"],
    artifact_detail["source_message_id"],
):
    st.caption(source_line)

st.markdown("### Content")
st.markdown(artifact_detail["content"])
