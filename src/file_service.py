from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from src.models import SharedFile, User, Workspace, WorkspaceMember
from src.storage_service import delete_stored_file, save_uploaded_file


class FileServiceError(Exception):
    """共享文件服务的基础业务异常。"""


class InvalidFileMetadataError(FileServiceError):
    """共享文件元数据无效。"""


class FileWorkspaceNotFoundError(FileServiceError):
    """目标 Workspace 不存在。"""


class FileUploaderNotFoundError(FileServiceError):
    """上传用户不存在。"""


class FileMembershipRequiredError(FileServiceError):
    """用户必须是目标 Workspace 成员。"""


class FileUserNotFoundError(FileServiceError):
    """请求用户不存在。"""


class SharedFileNotFoundError(FileServiceError):
    """共享文件不存在或不属于目标 Workspace。"""


def _normalize_required_text(value: str, field_name: str) -> str:
    if not isinstance(value, str):
        raise InvalidFileMetadataError(f"{field_name} 必须是字符串。")

    normalized_value = value.strip()
    if not normalized_value:
        raise InvalidFileMetadataError(f"{field_name} 不能为空。")
    return normalized_value


def _validate_stored_filename(stored_filename: str) -> None:
    if "/" in stored_filename or "\\" in stored_filename:
        raise InvalidFileMetadataError(
            "stored_filename 不能包含目录分隔符。"
        )


def _validate_relative_path(relative_path: str) -> None:
    posix_path = PurePosixPath(relative_path)
    windows_path = PureWindowsPath(relative_path)

    if (
        posix_path.is_absolute()
        or windows_path.is_absolute()
        or windows_path.drive
    ):
        raise InvalidFileMetadataError(
            "relative_path 必须是相对于 storage 根目录的路径。"
        )

    if ".." in posix_path.parts or ".." in windows_path.parts:
        raise InvalidFileMetadataError(
            "relative_path 不能包含上级目录片段。"
        )


def _validate_size_bytes(size_bytes: int) -> None:
    if (
        isinstance(size_bytes, bool)
        or not isinstance(size_bytes, int)
        or size_bytes < 0
    ):
        raise InvalidFileMetadataError(
            "size_bytes 必须是大于或等于 0 的整数。"
        )


def create_file_record(
    session: Session,
    workspace_id: int,
    uploader_user_id: int,
    original_filename: str,
    stored_filename: str,
    relative_path: str,
    size_bytes: int,
) -> SharedFile:
    try:
        workspace = session.get(Workspace, workspace_id)
        if workspace is None:
            raise FileWorkspaceNotFoundError("Workspace 不存在。")

        uploader = session.get(User, uploader_user_id)
        if uploader is None:
            raise FileUploaderNotFoundError("上传用户不存在。")

        membership_statement = select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == uploader_user_id,
        )
        if session.scalar(membership_statement) is None:
            raise FileMembershipRequiredError(
                "上传用户不是目标 Workspace 的成员。"
            )

        normalized_original_filename = _normalize_required_text(
            original_filename,
            "original_filename",
        )
        normalized_stored_filename = _normalize_required_text(
            stored_filename,
            "stored_filename",
        )
        _validate_stored_filename(normalized_stored_filename)

        normalized_relative_path = _normalize_required_text(
            relative_path,
            "relative_path",
        )
        _validate_relative_path(normalized_relative_path)
        _validate_size_bytes(size_bytes)

        shared_file = SharedFile(
            workspace=workspace,
            uploader=uploader,
            original_filename=normalized_original_filename,
            stored_filename=normalized_stored_filename,
            relative_path=normalized_relative_path,
            size_bytes=size_bytes,
        )
        session.add(shared_file)
        session.commit()
        session.refresh(shared_file)
        return shared_file
    except Exception:
        session.rollback()
        raise

def _validate_file_access(
    session: Session,
    workspace_id: int,
    requesting_user_id: int,
) -> None:
    if session.get(Workspace, workspace_id) is None:
        raise FileWorkspaceNotFoundError("Workspace 不存在。")

    if session.get(User, requesting_user_id) is None:
        raise FileUserNotFoundError("请求用户不存在。")

    membership_statement = select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == workspace_id,
        WorkspaceMember.user_id == requesting_user_id,
    )
    if session.scalar(membership_statement) is None:
        raise FileMembershipRequiredError(
            "请求用户不是目标 Workspace 的成员。"
        )


def list_files_for_workspace(
    session: Session,
    workspace_id: int,
    requesting_user_id: int,
) -> list[SharedFile]:
    _validate_file_access(session, workspace_id, requesting_user_id)

    statement = (
        select(SharedFile)
        .options(joinedload(SharedFile.uploader))
        .where(SharedFile.workspace_id == workspace_id)
        .order_by(SharedFile.created_at, SharedFile.id)
    )
    return list(session.scalars(statement))


def get_file_for_workspace(
    session: Session,
    file_id: int,
    workspace_id: int,
    requesting_user_id: int,
) -> SharedFile:
    _validate_file_access(session, workspace_id, requesting_user_id)

    statement = (
        select(SharedFile)
        .options(joinedload(SharedFile.uploader))
        .where(
            SharedFile.id == file_id,
            SharedFile.workspace_id == workspace_id,
        )
    )
    shared_file = session.scalar(statement)
    if shared_file is None:
        raise SharedFileNotFoundError(
            "共享文件不存在或不属于目标 Workspace。"
        )
    return shared_file


class UploadCompensationError(FileServiceError):
    """数据库失败且已保存文件的补偿清理失败。"""

    def __init__(
        self,
        database_error: Exception,
        cleanup_error: Exception,
    ) -> None:
        super().__init__("文件元数据创建失败，且补偿清理未完成。")
        self.database_error = database_error
        self.cleanup_error = cleanup_error


def _validate_upload_access(
    session: Session,
    workspace_id: int,
    uploader_user_id: int,
) -> None:
    if session.get(Workspace, workspace_id) is None:
        raise FileWorkspaceNotFoundError("Workspace 不存在。")

    if session.get(User, uploader_user_id) is None:
        raise FileUploaderNotFoundError("上传用户不存在。")

    membership_statement = select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == workspace_id,
        WorkspaceMember.user_id == uploader_user_id,
    )
    if session.scalar(membership_statement) is None:
        raise FileMembershipRequiredError(
            "上传用户不是目标 Workspace 的成员。"
        )


def create_shared_file_from_upload(
    session: Session,
    workspace_id: int,
    uploader_user_id: int,
    original_filename: str,
    content: bytes | bytearray,
    storage_root=None,
) -> SharedFile:
    _validate_upload_access(session, workspace_id, uploader_user_id)

    stored_file = save_uploaded_file(
        workspace_id=workspace_id,
        original_filename=original_filename,
        content=content,
        storage_root=storage_root,
    )

    try:
        return create_file_record(
            session=session,
            workspace_id=workspace_id,
            uploader_user_id=uploader_user_id,
            original_filename=stored_file.original_filename,
            stored_filename=stored_file.stored_filename,
            relative_path=stored_file.relative_path,
            size_bytes=stored_file.size_bytes,
        )
    except Exception as database_error:
        try:
            delete_stored_file(
                stored_file.relative_path,
                storage_root=storage_root,
                missing_ok=True,
            )
        except Exception as cleanup_error:
            raise UploadCompensationError(
                database_error,
                cleanup_error,
            ) from database_error
        raise


@dataclass(frozen=True)
class DeletedSharedFileResult:
    file_id: int
    original_filename: str
    metadata_deleted: bool
    stored_file_deleted: bool


class FileOwnerPermissionRequiredError(FileServiceError):
    """共享文件删除要求 Workspace Owner 权限。"""


class FileCleanupError(FileServiceError):
    """元数据已删除，但物理文件清理失败。"""

    def __init__(self, file_id: int, original_filename: str) -> None:
        super().__init__(
            "文件元数据已删除，但物理文件可能需要维护清理。"
        )
        self.file_id = file_id
        self.original_filename = original_filename


def delete_shared_file(
    session: Session,
    workspace_id: int,
    file_id: int,
    requesting_user_id: int,
    storage_root=None,
) -> DeletedSharedFileResult:
    if session.get(Workspace, workspace_id) is None:
        raise FileWorkspaceNotFoundError("Workspace 不存在。")

    if session.get(User, requesting_user_id) is None:
        raise FileUserNotFoundError("请求用户不存在。")

    membership_statement = select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == workspace_id,
        WorkspaceMember.user_id == requesting_user_id,
    )
    membership = session.scalar(membership_statement)
    if membership is None:
        raise FileMembershipRequiredError(
            "请求用户不是目标 Workspace 的成员。"
        )
    if membership.role != "owner":
        raise FileOwnerPermissionRequiredError(
            "只有 Workspace Owner 可以删除共享文件。"
        )

    file_statement = select(SharedFile).where(
        SharedFile.id == file_id,
        SharedFile.workspace_id == workspace_id,
    )
    shared_file = session.scalar(file_statement)
    if shared_file is None:
        raise SharedFileNotFoundError(
            "共享文件不存在或不属于目标 Workspace。"
        )

    deleted_file_id = shared_file.id
    original_filename = shared_file.original_filename
    relative_path = shared_file.relative_path

    try:
        session.delete(shared_file)
        session.commit()
    except Exception:
        session.rollback()
        raise

    try:
        delete_stored_file(
            relative_path,
            storage_root=storage_root,
            missing_ok=True,
        )
    except Exception as error:
        raise FileCleanupError(
            deleted_file_id,
            original_filename,
        ) from error

    return DeletedSharedFileResult(
        file_id=deleted_file_id,
        original_filename=original_filename,
        metadata_deleted=True,
        stored_file_deleted=True,
    )
