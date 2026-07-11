from pathlib import PurePosixPath

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from src.db import SessionLocal
from src.file_service import (
    FileCleanupError,
    FileMembershipRequiredError,
    FileOwnerPermissionRequiredError,
    FileServiceError,
    FileUserNotFoundError,
    FileWorkspaceNotFoundError,
    SharedFileNotFoundError,
    UploadCompensationError,
    create_shared_file_from_upload,
    delete_shared_file,
    get_file_for_workspace,
    list_files_for_workspace,
)
from src.storage_service import (
    FileTooLargeError,
    InvalidFileContentError,
    InvalidStoredFileError,
    StorageReadError,
    StorageServiceError,
    StoredFileNotFoundError,
    UnsupportedFileTypeError,
    read_stored_file,
)
from src.workspace_service import (
    WorkspaceServiceError,
    get_workspace_for_user,
    get_workspace_membership,
)


MIME_TYPES = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
}


def format_file_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"


def get_mime_type(filename: str) -> str:
    extension = PurePosixPath(filename).suffix.lower()
    return MIME_TYPES.get(extension, "application/octet-stream")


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

        workspace_name = current_workspace.name
        current_role = current_membership.role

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

        # 上传处理完成后查询，只把列表结果中的 file_id 用作操作标识。
        shared_files = list_files_for_workspace(
            session,
            current_workspace.id,
            current_user_id,
        )
        file_rows = []

        for listed_file in shared_files:
            file_id = listed_file.id
            try:
                verified_file = get_file_for_workspace(
                    session,
                    file_id=file_id,
                    workspace_id=current_workspace_id,
                    requesting_user_id=current_user_id,
                )
            except (
                FileWorkspaceNotFoundError,
                FileUserNotFoundError,
                FileMembershipRequiredError,
            ):
                st.session_state["current_workspace_id"] = None
                st.session_state.pop("pending_delete_file_id", None)
                st.error(
                    "The selected Workspace is unavailable or access was denied."
                )
                st.stop()
            except SharedFileNotFoundError:
                file_rows.append(
                    {
                        "id": file_id,
                        "original_filename": "Unavailable file",
                        "uploader_name": "—",
                        "size_bytes": 0,
                        "created_at": None,
                        "download_bytes": None,
                        "mime_type": "application/octet-stream",
                        "download_error": "This file is no longer available.",
                    }
                )
                continue
            except SQLAlchemyError:
                session.rollback()
                file_rows.append(
                    {
                        "id": file_id,
                        "original_filename": "Unavailable file",
                        "uploader_name": "—",
                        "size_bytes": 0,
                        "created_at": None,
                        "download_bytes": None,
                        "mime_type": "application/octet-stream",
                        "download_error": "This file is currently unavailable.",
                    }
                )
                continue

            download_error = None
            try:
                download_bytes = read_stored_file(
                    verified_file.relative_path
                )
            except StoredFileNotFoundError:
                download_bytes = None
                download_error = (
                    "The stored file is currently unavailable."
                )
            except (InvalidStoredFileError, StorageReadError):
                download_bytes = None
                download_error = (
                    "The stored file is currently unavailable."
                )
            except StorageServiceError:
                download_bytes = None
                download_error = (
                    "The stored file is currently unavailable."
                )

            # Session 关闭前转换为普通值；路径和 ORM 对象不离开此处。
            file_rows.append(
                {
                    "id": verified_file.id,
                    "original_filename": verified_file.original_filename,
                    "uploader_name": verified_file.uploader.display_name,
                    "size_bytes": verified_file.size_bytes,
                    "created_at": verified_file.created_at,
                    "download_bytes": download_bytes,
                    "mime_type": get_mime_type(
                        verified_file.original_filename
                    ),
                    "download_error": download_error,
                }
            )
except WorkspaceServiceError:
    st.session_state["current_workspace_id"] = None
    st.session_state.pop("pending_delete_file_id", None)
    st.error("The selected Workspace is unavailable or access was denied.")
    st.stop()
except FileServiceError:
    st.session_state["current_workspace_id"] = None
    st.session_state.pop("pending_delete_file_id", None)
    st.error("Shared files are unavailable for the selected Workspace.")
    st.stop()
except SQLAlchemyError:
    st.error("Shared files could not be loaded. Please try again later.")
    st.stop()

st.metric("Shared file count", len(file_rows))

if not file_rows:
    st.session_state.pop("pending_delete_file_id", None)
    st.info("No shared files have been uploaded to this Workspace.")
    st.stop()

current_file_ids = {file_row["id"] for file_row in file_rows}
pending_delete_file_id = st.session_state.get("pending_delete_file_id")
if (
    current_role != "owner"
    or not isinstance(pending_delete_file_id, int)
    or pending_delete_file_id not in current_file_ids
):
    st.session_state.pop("pending_delete_file_id", None)
    pending_delete_file_id = None

if current_role == "owner" and pending_delete_file_id is not None:
    pending_file = next(
        file_row
        for file_row in file_rows
        if file_row["id"] == pending_delete_file_id
    )
    st.warning(
        f'Delete "{pending_file["original_filename"]}" permanently? '
        "This action cannot be undone."
    )
    confirm_column, cancel_column = st.columns(2)

    if confirm_column.button(
        "Confirm Delete",
        key=f"confirm_delete_{pending_delete_file_id}",
        type="primary",
    ):
        try:
            with SessionLocal() as delete_session:
                delete_shared_file(
                    delete_session,
                    workspace_id=current_workspace_id,
                    file_id=pending_delete_file_id,
                    requesting_user_id=current_user_id,
                )
        except FileOwnerPermissionRequiredError:
            st.session_state.pop("pending_delete_file_id", None)
            with SessionLocal() as role_session:
                refreshed_membership = get_workspace_membership(
                    role_session,
                    workspace_id=current_workspace_id,
                    user_id=current_user_id,
                )
                current_role = (
                    refreshed_membership.role
                    if refreshed_membership is not None
                    else None
                )
            st.error("Owner permission is required to delete shared files.")
        except (
            FileMembershipRequiredError,
            FileUserNotFoundError,
            FileWorkspaceNotFoundError,
        ):
            st.session_state.pop("pending_delete_file_id", None)
            st.session_state["current_workspace_id"] = None
            st.error(
                "The selected Workspace is unavailable or access was denied."
            )
            st.stop()
        except SharedFileNotFoundError:
            st.session_state.pop("pending_delete_file_id", None)
            st.warning("The selected file is no longer available.")
            st.rerun()
        except FileCleanupError:
            st.session_state.pop("pending_delete_file_id", None)
            st.warning(
                "The file metadata was deleted, but storage cleanup may "
                "require administrator attention."
            )
            st.rerun()
        except SQLAlchemyError:
            st.error("The file could not be deleted. Please try again.")
        else:
            st.session_state.pop("pending_delete_file_id", None)
            st.success("The shared file was deleted.")
            st.rerun()

    if cancel_column.button(
        "Cancel",
        key=f"cancel_delete_{pending_delete_file_id}",
    ):
        st.session_state.pop("pending_delete_file_id", None)
        st.rerun()

column_widths = [3, 2, 1, 2, 1.5]
header_labels = ["Filename", "Uploaded By", "Size", "Uploaded At", "Download"]
if current_role == "owner":
    column_widths.append(1)
    header_labels.append("Delete")

header_columns = st.columns(column_widths)
for column, label in zip(header_columns, header_labels):
    column.markdown(f"**{label}**")

for file_row in file_rows:
    columns = st.columns(column_widths)
    columns[0].write(file_row["original_filename"])
    columns[1].write(file_row["uploader_name"])
    columns[2].write(format_file_size(file_row["size_bytes"]))
    columns[3].write(file_row["created_at"] or "—")

    if file_row["download_bytes"] is None:
        columns[4].caption(file_row["download_error"])
    else:
        columns[4].download_button(
            "Download",
            data=file_row["download_bytes"],
            file_name=file_row["original_filename"],
            mime=file_row["mime_type"],
            key=f'download_file_{file_row["id"]}',
        )

    if current_role == "owner":
        if columns[5].button(
            "Delete",
            key=f'delete_file_{file_row["id"]}',
        ):
            st.session_state["pending_delete_file_id"] = file_row["id"]
            st.rerun()