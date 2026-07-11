from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from src.storage_service import (
    MAX_FILE_SIZE_BYTES,
    FileTooLargeError,
    InvalidFileContentError,
    InvalidStorageFilenameError,
    InvalidStoredFileError,
    InvalidWorkspaceStoragePathError,
    StorageDeleteError,
    StorageFileAlreadyExistsError,
    StorageReadError,
    StorageWriteError,
    StoredFileNotFoundError,
    UnsupportedFileTypeError,
    build_relative_file_path,
    delete_stored_file,
    generate_stored_filename,
    read_stored_file,
    resolve_storage_path,
    save_uploaded_file,
)


@pytest.mark.parametrize(
    ("original_filename", "extension"),
    [
        ("report.pdf", ".pdf"),
        ("notes.txt", ".txt"),
        ("README.md", ".md"),
    ],
)
def test_generate_stored_filename_keeps_supported_extension(
    original_filename,
    extension,
):
    stored_filename = generate_stored_filename(original_filename)

    assert stored_filename.endswith(extension)


def test_uppercase_extension_is_normalized():
    stored_filename = generate_stored_filename("REPORT.PDF")

    assert stored_filename.endswith(".pdf")


def test_generated_filenames_are_unique():
    first = generate_stored_filename("report.pdf")
    second = generate_stored_filename("report.pdf")

    assert first != second


@pytest.mark.parametrize("original_filename", ["", "   "])
def test_blank_original_filename_is_rejected(original_filename):
    with pytest.raises(InvalidStorageFilenameError):
        generate_stored_filename(original_filename)


def test_filename_without_extension_is_rejected():
    with pytest.raises(UnsupportedFileTypeError):
        generate_stored_filename("README")


def test_unsupported_extension_is_rejected():
    with pytest.raises(UnsupportedFileTypeError):
        generate_stored_filename("archive.zip")


@pytest.mark.parametrize(
    "original_filename",
    ["../secret.pdf", "folder/../secret.pdf", r"folder\..\secret.pdf"],
)
def test_traversal_filename_is_rejected(original_filename):
    with pytest.raises(InvalidStorageFilenameError):
        generate_stored_filename(original_filename)


def test_generated_filename_has_no_directory_separator():
    stored_filename = generate_stored_filename("folder/report.pdf")

    assert "/" not in stored_filename
    assert "\\" not in stored_filename


def test_build_relative_file_path_uses_workspace_structure():
    relative_path = build_relative_file_path(1, "abc123.pdf")

    assert relative_path == "workspaces/1/files/abc123.pdf"


def test_different_workspaces_use_different_directories():
    first = build_relative_file_path(1, "abc123.pdf")
    second = build_relative_file_path(2, "abc123.pdf")

    assert first != second
    assert first.startswith("workspaces/1/")
    assert second.startswith("workspaces/2/")


@pytest.mark.parametrize("workspace_id", [0, -1])
def test_non_positive_workspace_id_is_rejected(workspace_id):
    with pytest.raises(InvalidWorkspaceStoragePathError):
        build_relative_file_path(workspace_id, "abc123.pdf")


@pytest.mark.parametrize("workspace_id", [True, False])
def test_boolean_workspace_id_is_rejected(workspace_id):
    with pytest.raises(InvalidWorkspaceStoragePathError):
        build_relative_file_path(workspace_id, "abc123.pdf")


@pytest.mark.parametrize(
    "stored_filename",
    ["files/abc123.pdf", r"files\abc123.pdf"],
)
def test_stored_filename_with_separator_is_rejected(stored_filename):
    with pytest.raises(InvalidStorageFilenameError):
        build_relative_file_path(1, stored_filename)


def test_built_relative_path_is_not_absolute():
    relative_path = build_relative_file_path(1, "abc123.pdf")

    assert not PurePosixPath(relative_path).is_absolute()
    assert not PureWindowsPath(relative_path).is_absolute()


def test_built_relative_path_has_no_parent_segment():
    relative_path = build_relative_file_path(1, "abc123.pdf")

    assert ".." not in PurePosixPath(relative_path).parts


def test_resolve_storage_path_stays_under_temp_root(tmp_path):
    relative_path = "workspaces/1/files/abc123.pdf"

    resolved_path = resolve_storage_path(relative_path, tmp_path)

    assert isinstance(resolved_path, Path)
    assert resolved_path == (
        tmp_path / "workspaces" / "1" / "files" / "abc123.pdf"
    ).resolve()
    assert resolved_path.is_relative_to(tmp_path.resolve())


def test_posix_absolute_storage_path_is_rejected(tmp_path):
    with pytest.raises(InvalidWorkspaceStoragePathError):
        resolve_storage_path("/outside/file.pdf", tmp_path)


def test_windows_absolute_storage_path_is_rejected(tmp_path):
    with pytest.raises(InvalidWorkspaceStoragePathError):
        resolve_storage_path(r"C:\outside\file.pdf", tmp_path)


@pytest.mark.parametrize(
    "relative_path",
    ["workspaces/../file.pdf", r"workspaces\..\file.pdf"],
)
def test_parent_storage_path_is_rejected(tmp_path, relative_path):
    with pytest.raises(InvalidWorkspaceStoragePathError):
        resolve_storage_path(relative_path, tmp_path)


def test_resolved_path_cannot_escape_storage_root(tmp_path):
    with pytest.raises(InvalidWorkspaceStoragePathError):
        resolve_storage_path(
            "workspaces/1/files/../../../../outside.pdf",
            tmp_path,
        )


def test_path_functions_do_not_create_directories_or_files(tmp_path):
    storage_root = tmp_path / "missing-storage"
    relative_path = build_relative_file_path(1, "abc123.pdf")

    resolved_path = resolve_storage_path(relative_path, storage_root)

    assert not storage_root.exists()
    assert not resolved_path.exists()


@pytest.mark.parametrize(
    ("original_filename", "content"),
    [
        ("report.pdf", b"%PDF-test"),
        ("notes.txt", b"plain text"),
        ("README.md", b"# Markdown"),
    ],
)
def test_save_uploaded_file_writes_supported_content(
    tmp_path,
    original_filename,
    content,
):
    result = save_uploaded_file(1, original_filename, content, tmp_path)

    assert result.absolute_path.read_bytes() == content


def test_saved_file_size_matches_content_length(tmp_path):
    content = b"file content"
    result = save_uploaded_file(1, "notes.txt", content, tmp_path)
    assert result.size_bytes == len(content)


def test_saved_relative_path_uses_posix_style(tmp_path):
    result = save_uploaded_file(1, "report.pdf", b"content", tmp_path)

    assert result.relative_path == (
        f"workspaces/1/files/{result.stored_filename}"
    )
    assert "\\" not in result.relative_path


def test_saved_absolute_path_stays_inside_storage_root(tmp_path):
    result = save_uploaded_file(1, "report.pdf", b"content", tmp_path)
    assert result.absolute_path.is_relative_to(tmp_path.resolve())


def test_save_creates_workspace_files_directory(tmp_path):
    result = save_uploaded_file(7, "report.pdf", b"content", tmp_path)

    assert result.absolute_path.parent == (
        tmp_path / "workspaces" / "7" / "files"
    )
    assert result.absolute_path.parent.is_dir()


def test_different_workspaces_save_to_different_directories(tmp_path):
    first = save_uploaded_file(1, "report.pdf", b"first", tmp_path)
    second = save_uploaded_file(2, "report.pdf", b"second", tmp_path)

    assert first.absolute_path.parent != second.absolute_path.parent
    assert first.absolute_path.parts[-3] == "1"
    assert second.absolute_path.parts[-3] == "2"


def test_same_original_filename_generates_different_files(tmp_path):
    first = save_uploaded_file(1, "report.pdf", b"first", tmp_path)
    second = save_uploaded_file(1, "report.pdf", b"second", tmp_path)

    assert first.stored_filename != second.stored_filename
    assert first.absolute_path != second.absolute_path


def test_saved_file_content_exactly_matches_input(tmp_path):
    content = bytes(range(256))
    result = save_uploaded_file(1, "data.txt", content, tmp_path)
    assert result.absolute_path.read_bytes() == content


def test_bytearray_content_is_saved_as_bytes(tmp_path):
    content = bytearray(b"mutable input")
    result = save_uploaded_file(1, "notes.txt", content, tmp_path)

    assert result.absolute_path.read_bytes() == bytes(content)
    assert result.size_bytes == len(content)


@pytest.mark.parametrize("content", [b"", bytearray()])
def test_empty_content_is_rejected(tmp_path, content):
    with pytest.raises(InvalidFileContentError):
        save_uploaded_file(1, "notes.txt", content, tmp_path)


@pytest.mark.parametrize("content", ["text", None, 123, memoryview(b"x")])
def test_non_bytes_content_is_rejected(tmp_path, content):
    with pytest.raises(InvalidFileContentError):
        save_uploaded_file(1, "notes.txt", content, tmp_path)


def test_file_larger_than_limit_is_rejected(tmp_path):
    content = b"x" * (MAX_FILE_SIZE_BYTES + 1)

    with pytest.raises(FileTooLargeError):
        save_uploaded_file(1, "large.pdf", content, tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_unsupported_extension_is_rejected_when_saving(tmp_path):
    with pytest.raises(UnsupportedFileTypeError):
        save_uploaded_file(1, "archive.zip", b"content", tmp_path)


def test_existing_target_is_not_overwritten(tmp_path, monkeypatch):
    class FixedUuid:
        hex = "a" * 32

    monkeypatch.setattr("src.storage_service.uuid4", lambda: FixedUuid())
    first = save_uploaded_file(1, "report.pdf", b"original", tmp_path)

    with pytest.raises(StorageFileAlreadyExistsError):
        save_uploaded_file(1, "report.pdf", b"replacement", tmp_path)

    assert first.absolute_path.read_bytes() == b"original"


def test_write_error_removes_partial_target(tmp_path, monkeypatch):
    original_open = Path.open
    attempted_path = None

    def failing_open(path, mode="r", *args, **kwargs):
        nonlocal attempted_path
        attempted_path = path
        handle = original_open(path, mode, *args, **kwargs)
        handle.write(b"partial")
        handle.close()
        raise OSError("simulated write failure")

    monkeypatch.setattr(Path, "open", failing_open)

    with pytest.raises(StorageWriteError) as error_info:
        save_uploaded_file(1, "report.pdf", b"complete", tmp_path)

    assert error_info.value.__cause__ is not None
    assert attempted_path is not None
    assert not attempted_path.exists()
    assert attempted_path.parent.is_dir()


def test_save_does_not_create_runtime_database(tmp_path, monkeypatch):
    isolated_storage = tmp_path / "storage"
    monkeypatch.setattr(
        "src.storage_service.DEFAULT_STORAGE_ROOT",
        isolated_storage,
    )

    result = save_uploaded_file(1, "notes.txt", b"content")

    assert result.absolute_path.exists()
    assert not (isolated_storage / "team_workspace.db").exists()


def test_delete_stored_file_removes_file_inside_root(tmp_path):
    result = save_uploaded_file(1, "notes.txt", b"content", tmp_path)

    delete_stored_file(result.relative_path, tmp_path)

    assert not result.absolute_path.exists()


def test_deleted_file_no_longer_exists(tmp_path):
    result = save_uploaded_file(1, "notes.txt", b"content", tmp_path)
    delete_stored_file(result.relative_path, tmp_path)
    assert result.absolute_path.exists() is False


def test_delete_missing_file_is_allowed_by_default(tmp_path):
    delete_stored_file("workspaces/1/files/missing.txt", tmp_path)


def test_delete_missing_file_can_be_rejected(tmp_path):
    with pytest.raises(StoredFileNotFoundError):
        delete_stored_file(
            "workspaces/1/files/missing.txt",
            tmp_path,
            missing_ok=False,
        )


def test_delete_rejects_absolute_path(tmp_path):
    with pytest.raises(InvalidWorkspaceStoragePathError):
        delete_stored_file(str(tmp_path / "file.txt"), tmp_path)


def test_delete_rejects_parent_path_segment(tmp_path):
    with pytest.raises(InvalidWorkspaceStoragePathError):
        delete_stored_file("../outside.txt", tmp_path)


def test_delete_rejects_directory_target(tmp_path):
    target_directory = tmp_path / "workspaces" / "1" / "files"
    target_directory.mkdir(parents=True)

    with pytest.raises(StorageDeleteError):
        delete_stored_file("workspaces/1/files", tmp_path)

    assert target_directory.is_dir()


def test_delete_keeps_parent_directory(tmp_path):
    result = save_uploaded_file(1, "notes.txt", b"content", tmp_path)
    parent_directory = result.absolute_path.parent

    delete_stored_file(result.relative_path, tmp_path)

    assert parent_directory.is_dir()


def test_delete_cannot_remove_file_outside_root(tmp_path):
    storage_root = tmp_path / "storage"
    outside_file = tmp_path / "outside.txt"
    outside_file.write_bytes(b"keep")

    with pytest.raises(InvalidWorkspaceStoragePathError):
        delete_stored_file("../outside.txt", storage_root)

    assert outside_file.read_bytes() == b"keep"


@pytest.mark.parametrize(
    ("original_filename", "content"),
    [
        ("report.pdf", b"%PDF-readable"),
        ("notes.txt", b"readable text"),
        ("README.md", b"# Readable Markdown"),
    ],
)
def test_read_stored_file_returns_supported_file_bytes(
    tmp_path,
    original_filename,
    content,
):
    result = save_uploaded_file(1, original_filename, content, tmp_path)

    assert read_stored_file(result.relative_path, tmp_path) == content


def test_read_content_exactly_matches_original_bytes(tmp_path):
    content = bytes(range(256))
    result = save_uploaded_file(1, "data.txt", content, tmp_path)

    assert read_stored_file(result.relative_path, tmp_path) == content


def test_read_missing_file_is_rejected(tmp_path):
    with pytest.raises(StoredFileNotFoundError):
        read_stored_file("workspaces/1/files/missing.txt", tmp_path)


def test_read_directory_target_is_rejected(tmp_path):
    directory = tmp_path / "workspaces" / "1" / "files"
    directory.mkdir(parents=True)

    with pytest.raises(InvalidStoredFileError):
        read_stored_file("workspaces/1/files", tmp_path)


def test_read_posix_absolute_path_is_rejected(tmp_path):
    with pytest.raises(InvalidWorkspaceStoragePathError):
        read_stored_file("/outside/file.txt", tmp_path)


def test_read_windows_absolute_path_is_rejected(tmp_path):
    with pytest.raises(InvalidWorkspaceStoragePathError):
        read_stored_file(r"C:\outside\file.txt", tmp_path)


def test_read_parent_path_segment_is_rejected(tmp_path):
    with pytest.raises(InvalidWorkspaceStoragePathError):
        read_stored_file("../outside.txt", tmp_path)


def test_read_cannot_access_file_outside_storage_root(tmp_path):
    storage_root = tmp_path / "storage"
    outside_file = tmp_path / "outside.txt"
    outside_file.write_bytes(b"private")

    with pytest.raises(InvalidWorkspaceStoragePathError):
        read_stored_file("../outside.txt", storage_root)

    assert outside_file.read_bytes() == b"private"


def test_read_does_not_change_file_content(tmp_path):
    content = b"unchanged"
    result = save_uploaded_file(1, "notes.txt", content, tmp_path)

    read_stored_file(result.relative_path, tmp_path)

    assert result.absolute_path.read_bytes() == content


def test_read_missing_file_creates_nothing(tmp_path):
    storage_root = tmp_path / "missing-storage"

    with pytest.raises(StoredFileNotFoundError):
        read_stored_file("workspaces/1/files/missing.txt", storage_root)

    assert not storage_root.exists()


def test_non_regular_file_is_rejected(tmp_path, monkeypatch):
    result = save_uploaded_file(1, "notes.txt", b"content", tmp_path)
    original_is_file = Path.is_file

    def report_non_regular(path):
        if path == result.absolute_path:
            return False
        return original_is_file(path)

    monkeypatch.setattr(Path, "is_file", report_non_regular)

    with pytest.raises(InvalidStoredFileError):
        read_stored_file(result.relative_path, tmp_path)


def test_read_os_error_is_wrapped(tmp_path, monkeypatch):
    result = save_uploaded_file(1, "notes.txt", b"content", tmp_path)

    def failing_read(path):
        del path
        raise PermissionError("simulated read failure")

    monkeypatch.setattr(Path, "read_bytes", failing_read)

    with pytest.raises(StorageReadError) as error_info:
        read_stored_file(result.relative_path, tmp_path)

    assert isinstance(error_info.value.__cause__, PermissionError)
