from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from src.storage_service import (
    InvalidStorageFilenameError,
    InvalidWorkspaceStoragePathError,
    UnsupportedFileTypeError,
    build_relative_file_path,
    generate_stored_filename,
    resolve_storage_path,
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