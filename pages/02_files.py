import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from src.db import SessionLocal
from src.file_service import (
    FileServiceError,
    UploadCompensationError,
    create_shared_file_from_upload,
    list_files_for_workspace,
)
from src.storage_service import (
    FileTooLargeError,
    InvalidFileContentError,
    StorageServiceError,
    UnsupportedFileTypeError,
)
from src.workspace_service import WorkspaceServiceError, get_workspace_for_user


def format_file_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"


st.title("Shared Files")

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
        workspace_name = current_workspace.name

        st.subheader(workspace_name)
        st.markdown("### Upload a shared file")
        st.caption("Supported formats: PDF, TXT, and Markdown. Maximum: 20 MB.")
        uploaded_file = st.file_uploader(
            "Choose one file",
            type=["pdf", "txt", "md"],
            accept_multiple_files=False,
        )
        upload_submitted = st.button("Upload", type="primary")

        if upload_submitted:
            if uploaded_file is None:
                st.warning("Please choose a file before clicking Upload.")
            else:
                try:
                    created_file = create_shared_file_from_upload(
                        session,
                        workspace_id=current_workspace_id,
                        uploader_user_id=current_user_id,
                        original_filename=uploaded_file.name,
                        content=uploaded_file.getvalue(),
                    )
                except UnsupportedFileTypeError:
                    st.error(
                        "Unsupported file format. Please upload a PDF, TXT, "
                        "or Markdown file."
                    )
                except InvalidFileContentError:
                    st.error("The selected file is empty or has invalid content.")
                except FileTooLargeError:
                    st.error("The selected file exceeds the 20 MB limit.")
                except UploadCompensationError:
                    st.error(
                        "The upload did not complete cleanly. Please ask an "
                        "administrator to check the storage."
                    )
                except StorageServiceError:
                    st.error("The file could not be stored. Please try again.")
                except FileServiceError:
                    st.error("The file upload could not be completed.")
                except SQLAlchemyError:
                    session.rollback()
                    st.error("The file upload could not be completed.")
                else:
                    st.success(
                        f'File "{created_file.original_filename}" uploaded.'
                    )

        # 上传处理完成后查询，确保页面展示当前 Workspace 的最新列表。
        shared_files = list_files_for_workspace(
            session,
            current_workspace.id,
            current_user_id,
        )

        # Session 关闭前转换为页面展示所需的普通值。
        file_rows = [
            {
                "Filename": shared_file.original_filename,
                "Uploaded By": shared_file.uploader.display_name,
                "Size": format_file_size(shared_file.size_bytes),
                "Uploaded At": shared_file.created_at,
            }
            for shared_file in shared_files
        ]
except WorkspaceServiceError:
    st.session_state["current_workspace_id"] = None
    st.error("The selected Workspace is unavailable or access was denied.")
    st.stop()
except FileServiceError:
    st.session_state["current_workspace_id"] = None
    st.error("Shared files are unavailable for the selected Workspace.")
    st.stop()
except SQLAlchemyError:
    st.error("Shared files could not be loaded. Please try again later.")
    st.stop()

st.metric("Shared file count", len(file_rows))

if not file_rows:
    st.info("No shared files have been uploaded to this Workspace.")
    st.stop()

st.dataframe(file_rows, hide_index=True, width="stretch")