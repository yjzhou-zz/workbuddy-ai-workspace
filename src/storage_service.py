from pathlib import Path, PurePosixPath, PureWindowsPath
from uuid import uuid4


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORAGE_ROOT = PROJECT_ROOT / "storage"
SUPPORTED_FILE_EXTENSIONS = {".pdf", ".txt", ".md"}


class StorageServiceError(Exception):
    """共享文件存储服务的基础业务异常。"""


class InvalidStorageFilenameError(StorageServiceError):
    """存储文件名无效。"""


class UnsupportedFileTypeError(StorageServiceError):
    """文件类型不受支持。"""


class InvalidWorkspaceStoragePathError(StorageServiceError):
    """Workspace 存储路径无效。"""


def generate_stored_filename(original_filename: str) -> str:
    if not isinstance(original_filename, str):
        raise InvalidStorageFilenameError("original_filename 必须是字符串。")

    normalized_name = original_filename.strip()
    if not normalized_name:
        raise InvalidStorageFilenameError("original_filename 不能为空。")

    path_text = normalized_name.replace("\\", "/")
    path_parts = PurePosixPath(path_text).parts
    if ".." in path_parts:
        raise InvalidStorageFilenameError("original_filename 不能包含路径穿越。")

    final_name = path_text.rsplit("/", maxsplit=1)[-1]
    if not final_name or final_name in {".", ".."}:
        raise InvalidStorageFilenameError("original_filename 无效。")

    extension = PurePosixPath(final_name).suffix.lower()
    if not extension:
        raise UnsupportedFileTypeError("文件缺少扩展名。")
    if extension not in SUPPORTED_FILE_EXTENSIONS:
        raise UnsupportedFileTypeError("文件类型不受支持。")

    return f"{uuid4().hex}{extension}"


def build_relative_file_path(
    workspace_id: int,
    stored_filename: str,
) -> str:
    if (
        isinstance(workspace_id, bool)
        or not isinstance(workspace_id, int)
        or workspace_id <= 0
    ):
        raise InvalidWorkspaceStoragePathError(
            "workspace_id 必须是正整数。"
        )

    if not isinstance(stored_filename, str):
        raise InvalidStorageFilenameError("stored_filename 必须是字符串。")

    normalized_filename = stored_filename.strip()
    if not normalized_filename:
        raise InvalidStorageFilenameError("stored_filename 不能为空。")
    if "/" in normalized_filename or "\\" in normalized_filename:
        raise InvalidStorageFilenameError(
            "stored_filename 不能包含目录分隔符。"
        )
    if normalized_filename in {".", ".."}:
        raise InvalidStorageFilenameError("stored_filename 无效。")

    relative_path = PurePosixPath(
        "workspaces",
        str(workspace_id),
        "files",
        normalized_filename,
    )
    if relative_path.is_absolute() or ".." in relative_path.parts:
        raise InvalidWorkspaceStoragePathError("Workspace 相对路径无效。")
    return relative_path.as_posix()


def resolve_storage_path(
    relative_path: str,
    storage_root: str | Path | None = None,
) -> Path:
    if not isinstance(relative_path, (str, Path)):
        raise InvalidWorkspaceStoragePathError(
            "relative_path 必须是字符串或 Path。"
        )

    path_text = str(relative_path).strip()
    if not path_text:
        raise InvalidWorkspaceStoragePathError("relative_path 不能为空。")

    posix_path = PurePosixPath(path_text)
    windows_path = PureWindowsPath(path_text)
    if (
        posix_path.is_absolute()
        or windows_path.is_absolute()
        or windows_path.drive
    ):
        raise InvalidWorkspaceStoragePathError("不允许使用绝对路径。")
    if ".." in posix_path.parts or ".." in windows_path.parts:
        raise InvalidWorkspaceStoragePathError("路径不能包含上级目录片段。")

    root = Path(
        DEFAULT_STORAGE_ROOT if storage_root is None else storage_root
    ).resolve()
    normalized_parts = PurePosixPath(path_text.replace("\\", "/")).parts
    resolved_path = root.joinpath(*normalized_parts).resolve()

    try:
        resolved_path.relative_to(root)
    except ValueError as error:
        raise InvalidWorkspaceStoragePathError(
            "解析后的路径超出 storage 根目录。"
        ) from error

    return resolved_path