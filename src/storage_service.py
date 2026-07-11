from dataclasses import dataclass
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

MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True)
class StoredFileResult:
    original_filename: str
    stored_filename: str
    relative_path: str
    size_bytes: int
    absolute_path: Path


class InvalidFileContentError(StorageServiceError):
    """上传文件内容无效。"""


class FileTooLargeError(StorageServiceError):
    """上传文件超过大小限制。"""


class StorageFileAlreadyExistsError(StorageServiceError):
    """目标存储文件已经存在。"""


class StorageWriteError(StorageServiceError):
    """上传文件写入失败。"""


def save_uploaded_file(
    workspace_id: int,
    original_filename: str,
    content: bytes | bytearray,
    storage_root: str | Path | None = None,
) -> StoredFileResult:
    if not isinstance(content, (bytes, bytearray)):
        raise InvalidFileContentError("content 必须是 bytes 或 bytearray。")

    file_content = bytes(content)
    if not file_content:
        raise InvalidFileContentError("上传文件内容不能为空。")
    if len(file_content) > MAX_FILE_SIZE_BYTES:
        raise FileTooLargeError("上传文件不能超过 20 MB。")

    normalized_original_filename = (
        original_filename.strip()
        if isinstance(original_filename, str)
        else original_filename
    )
    stored_filename = generate_stored_filename(original_filename)
    relative_path = build_relative_file_path(workspace_id, stored_filename)
    absolute_path = resolve_storage_path(relative_path, storage_root)

    try:
        absolute_path.parent.mkdir(parents=True, exist_ok=True)
        with absolute_path.open("xb") as target_file:
            written_size = target_file.write(file_content)
            if written_size != len(file_content):
                raise OSError("incomplete storage write")
    except FileExistsError as error:
        raise StorageFileAlreadyExistsError(
            "目标存储文件已经存在。"
        ) from error
    except Exception as error:
        try:
            absolute_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise StorageWriteError("上传文件写入失败。") from error

    return StoredFileResult(
        original_filename=normalized_original_filename,
        stored_filename=stored_filename,
        relative_path=relative_path,
        size_bytes=len(file_content),
        absolute_path=absolute_path,
    )


class StoredFileNotFoundError(StorageServiceError):
    """目标存储文件不存在。"""


class StorageDeleteError(StorageServiceError):
    """目标存储文件删除失败。"""


def delete_stored_file(
    relative_path: str,
    storage_root: str | Path | None = None,
    missing_ok: bool = True,
) -> None:
    absolute_path = resolve_storage_path(relative_path, storage_root)

    if absolute_path.is_dir():
        raise StorageDeleteError("目标路径不是可删除的文件。")

    try:
        absolute_path.unlink()
    except FileNotFoundError as error:
        if missing_ok:
            return
        raise StoredFileNotFoundError("目标存储文件不存在。") from error
    except OSError as error:
        raise StorageDeleteError("目标存储文件删除失败。") from error


class InvalidStoredFileError(StorageServiceError):
    """目标不是可读取的普通文件。"""


class StorageReadError(StorageServiceError):
    """目标存储文件读取失败。"""


def read_stored_file(
    relative_path: str,
    storage_root: str | Path | None = None,
) -> bytes:
    absolute_path = resolve_storage_path(relative_path, storage_root)

    if not absolute_path.exists():
        raise StoredFileNotFoundError("目标存储文件不存在。")
    if absolute_path.is_dir() or not absolute_path.is_file():
        raise InvalidStoredFileError("目标不是可读取的普通文件。")

    try:
        return absolute_path.read_bytes()
    except FileNotFoundError as error:
        raise StoredFileNotFoundError("目标存储文件不存在。") from error
    except (IsADirectoryError, NotADirectoryError) as error:
        raise InvalidStoredFileError(
            "目标不是可读取的普通文件。"
        ) from error
    except OSError as error:
        raise StorageReadError("目标存储文件读取失败。") from error
