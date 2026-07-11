from pathlib import PurePosixPath

import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database
from src.file_service import (
    FileCleanupError,
    FileMembershipRequiredError,
    FileOwnerPermissionRequiredError,
    FileUploaderNotFoundError,
    FileUserNotFoundError,
    FileWorkspaceNotFoundError,
    InvalidFileMetadataError,
    SharedFileNotFoundError,
    UploadCompensationError,
    create_file_record,
    delete_shared_file,
    create_shared_file_from_upload,
    get_file_for_workspace,
    list_files_for_workspace,
)
from src.models import SharedFile, User, Workspace, WorkspaceMember
from src.storage_service import (
    InvalidFileContentError,
    StorageDeleteError,
    UnsupportedFileTypeError,
    resolve_storage_path,
)


@pytest.fixture
def session(tmp_path):
    database_path = tmp_path / "test_file_service.db"
    engine = create_engine_for_url(f"sqlite:///{database_path.as_posix()}")
    initialize_database(engine)
    with Session(engine) as database_session:
        yield database_session
    engine.dispose()


@pytest.fixture
def workspace_members(session):
    owner = User(display_name="张三")
    member = User(display_name="李四")
    non_member = User(display_name="王五")
    workspace = Workspace(name="产品团队", creator=owner)
    workspace.memberships.extend(
        [
            WorkspaceMember(user=owner, role="owner"),
            WorkspaceMember(user=member, role="member"),
        ]
    )
    session.add_all([workspace, non_member])
    session.commit()
    return workspace, owner, member, non_member


def create_valid_record(session, workspace_id, uploader_user_id, **changes):
    metadata = {
        "original_filename": "需求说明.md",
        "stored_filename": "stored-name.md",
        "relative_path": "workspaces/1/files/stored-name.md",
        "size_bytes": 128,
    }
    metadata.update(changes)
    return create_file_record(
        session,
        workspace_id,
        uploader_user_id,
        **metadata,
    )


def test_workspace_member_can_create_file_record(session, workspace_members):
    workspace, _, member, _ = workspace_members

    shared_file = create_valid_record(session, workspace.id, member.id)

    assert shared_file.id is not None


def test_created_record_has_correct_workspace_id(session, workspace_members):
    workspace, owner, _, _ = workspace_members

    shared_file = create_valid_record(session, workspace.id, owner.id)

    assert shared_file.workspace_id == workspace.id


def test_created_record_has_correct_uploader_id(session, workspace_members):
    workspace, _, member, _ = workspace_members

    shared_file = create_valid_record(session, workspace.id, member.id)

    assert shared_file.uploaded_by_user_id == member.id


def test_filenames_are_trimmed(session, workspace_members):
    workspace, owner, _, _ = workspace_members

    shared_file = create_valid_record(
        session,
        workspace.id,
        owner.id,
        original_filename="  需求说明.md  ",
        stored_filename="  stored-name.md  ",
    )

    assert shared_file.original_filename == "需求说明.md"
    assert shared_file.stored_filename == "stored-name.md"


def test_non_member_cannot_create_file_record(session, workspace_members):
    workspace, _, _, non_member = workspace_members

    with pytest.raises(FileMembershipRequiredError):
        create_valid_record(session, workspace.id, non_member.id)


def test_unknown_workspace_is_rejected(session, workspace_members):
    _, owner, _, _ = workspace_members

    with pytest.raises(FileWorkspaceNotFoundError):
        create_valid_record(session, 999, owner.id)


def test_unknown_uploader_is_rejected(session, workspace_members):
    workspace, _, _, _ = workspace_members

    with pytest.raises(FileUploaderNotFoundError):
        create_valid_record(session, workspace.id, 999)


@pytest.mark.parametrize("original_filename", ["", "   "])
def test_blank_original_filename_is_rejected(
    session,
    workspace_members,
    original_filename,
):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(InvalidFileMetadataError):
        create_valid_record(
            session,
            workspace.id,
            owner.id,
            original_filename=original_filename,
        )


@pytest.mark.parametrize("stored_filename", ["", "   "])
def test_blank_stored_filename_is_rejected(
    session,
    workspace_members,
    stored_filename,
):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(InvalidFileMetadataError):
        create_valid_record(
            session,
            workspace.id,
            owner.id,
            stored_filename=stored_filename,
        )


@pytest.mark.parametrize(
    "stored_filename",
    ["files/name.txt", r"files\name.txt"],
)
def test_stored_filename_with_separator_is_rejected(
    session,
    workspace_members,
    stored_filename,
):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(InvalidFileMetadataError):
        create_valid_record(
            session,
            workspace.id,
            owner.id,
            stored_filename=stored_filename,
        )


@pytest.mark.parametrize("relative_path", ["", "   "])
def test_blank_relative_path_is_rejected(
    session,
    workspace_members,
    relative_path,
):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(InvalidFileMetadataError):
        create_valid_record(
            session,
            workspace.id,
            owner.id,
            relative_path=relative_path,
        )


def test_windows_absolute_path_is_rejected(session, workspace_members):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(InvalidFileMetadataError):
        create_valid_record(
            session,
            workspace.id,
            owner.id,
            relative_path=r"C:\storage\file.txt",
        )


def test_posix_absolute_path_is_rejected(session, workspace_members):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(InvalidFileMetadataError):
        create_valid_record(
            session,
            workspace.id,
            owner.id,
            relative_path="/storage/file.txt",
        )


@pytest.mark.parametrize(
    "relative_path",
    ["workspaces/../file.txt", r"workspaces\..\file.txt"],
)
def test_parent_path_segment_is_rejected(
    session,
    workspace_members,
    relative_path,
):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(InvalidFileMetadataError):
        create_valid_record(
            session,
            workspace.id,
            owner.id,
            relative_path=relative_path,
        )


def test_negative_size_is_rejected(session, workspace_members):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(InvalidFileMetadataError):
        create_valid_record(
            session,
            workspace.id,
            owner.id,
            size_bytes=-1,
        )


@pytest.mark.parametrize("size_bytes", [1.5, "128", None])
def test_non_integer_size_is_rejected(
    session,
    workspace_members,
    size_bytes,
):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(InvalidFileMetadataError):
        create_valid_record(
            session,
            workspace.id,
            owner.id,
            size_bytes=size_bytes,
        )


@pytest.mark.parametrize("size_bytes", [True, False])
def test_boolean_size_is_rejected(
    session,
    workspace_members,
    size_bytes,
):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(InvalidFileMetadataError):
        create_valid_record(
            session,
            workspace.id,
            owner.id,
            size_bytes=size_bytes,
        )


def test_failure_rolls_back_pending_file_record(session, workspace_members):
    workspace, owner, _, _ = workspace_members
    session.add(
        SharedFile(
            workspace=workspace,
            uploader=owner,
            original_filename="pending.txt",
            stored_filename="pending.txt",
            relative_path="workspaces/1/files/pending.txt",
            size_bytes=10,
        )
    )

    with pytest.raises(InvalidFileMetadataError):
        create_valid_record(
            session,
            workspace.id,
            owner.id,
            original_filename="   ",
        )

    assert list(session.scalars(select(SharedFile))) == []


def test_workspace_member_can_list_files(session, workspace_members):
    workspace, _, member, _ = workspace_members
    shared_file = create_valid_record(session, workspace.id, member.id)

    files = list_files_for_workspace(session, workspace.id, member.id)

    assert [item.id for item in files] == [shared_file.id]


def test_owner_can_list_files(session, workspace_members):
    workspace, owner, _, _ = workspace_members
    create_valid_record(session, workspace.id, owner.id)

    files = list_files_for_workspace(session, workspace.id, owner.id)

    assert len(files) == 1


def test_member_can_list_files(session, workspace_members):
    workspace, owner, member, _ = workspace_members
    create_valid_record(session, workspace.id, owner.id)

    files = list_files_for_workspace(session, workspace.id, member.id)

    assert len(files) == 1


def test_empty_workspace_file_list_is_empty(session, workspace_members):
    workspace, owner, _, _ = workspace_members

    assert list_files_for_workspace(session, workspace.id, owner.id) == []


def test_file_list_has_stable_created_at_and_id_order(
    session,
    workspace_members,
):
    from datetime import datetime, timezone

    workspace, owner, _, _ = workspace_members
    first = create_valid_record(
        session,
        workspace.id,
        owner.id,
        stored_filename="first.txt",
    )
    second = create_valid_record(
        session,
        workspace.id,
        owner.id,
        stored_filename="second.txt",
    )
    third = create_valid_record(
        session,
        workspace.id,
        owner.id,
        stored_filename="third.txt",
    )
    same_time = datetime(2026, 1, 2, tzinfo=timezone.utc)
    first.created_at = same_time
    second.created_at = same_time
    third.created_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    session.commit()

    files = list_files_for_workspace(session, workspace.id, owner.id)

    assert [item.id for item in files] == [third.id, first.id, second.id]


def test_file_list_preloads_uploader_name(session, workspace_members):
    workspace, _, member, _ = workspace_members
    create_valid_record(session, workspace.id, member.id)

    files = list_files_for_workspace(session, workspace.id, member.id)
    session.expunge_all()

    assert files[0].uploader.display_name == "李四"


def test_non_member_cannot_list_files(session, workspace_members):
    workspace, _, _, non_member = workspace_members

    with pytest.raises(FileMembershipRequiredError):
        list_files_for_workspace(session, workspace.id, non_member.id)


def test_unknown_user_cannot_list_files(session, workspace_members):
    workspace, _, _, _ = workspace_members

    with pytest.raises(FileUserNotFoundError):
        list_files_for_workspace(session, workspace.id, 999)


def test_unknown_workspace_cannot_list_files(session, workspace_members):
    _, owner, _, _ = workspace_members

    with pytest.raises(FileWorkspaceNotFoundError):
        list_files_for_workspace(session, 999, owner.id)


def test_file_lists_are_isolated_by_workspace(session, workspace_members):
    first_workspace, first_owner, _, _ = workspace_members
    second_owner = User(display_name="赵六")
    second_workspace = Workspace(name="设计团队", creator=second_owner)
    second_workspace.memberships.append(
        WorkspaceMember(user=second_owner, role="owner")
    )
    session.add(second_workspace)
    session.commit()
    first_file = create_valid_record(
        session,
        first_workspace.id,
        first_owner.id,
        stored_filename="first.txt",
    )
    second_file = create_valid_record(
        session,
        second_workspace.id,
        second_owner.id,
        stored_filename="second.txt",
    )

    files = list_files_for_workspace(
        session,
        second_workspace.id,
        second_owner.id,
    )

    assert [item.id for item in files] == [second_file.id]
    assert first_file.id not in {item.id for item in files}


def test_member_can_get_workspace_file(session, workspace_members):
    workspace, owner, member, _ = workspace_members
    shared_file = create_valid_record(session, workspace.id, owner.id)

    result = get_file_for_workspace(
        session,
        shared_file.id,
        workspace.id,
        member.id,
    )

    assert result.id == shared_file.id


def test_regular_member_can_get_file(session, workspace_members):
    workspace, owner, member, _ = workspace_members
    shared_file = create_valid_record(session, workspace.id, owner.id)

    result = get_file_for_workspace(
        session,
        shared_file.id,
        workspace.id,
        member.id,
    )

    assert result.uploader.display_name == owner.display_name


def test_non_member_cannot_get_file(session, workspace_members):
    workspace, owner, _, non_member = workspace_members
    shared_file = create_valid_record(session, workspace.id, owner.id)

    with pytest.raises(FileMembershipRequiredError):
        get_file_for_workspace(
            session,
            shared_file.id,
            workspace.id,
            non_member.id,
        )


def test_unknown_user_cannot_get_file(session, workspace_members):
    workspace, owner, _, _ = workspace_members
    shared_file = create_valid_record(session, workspace.id, owner.id)

    with pytest.raises(FileUserNotFoundError):
        get_file_for_workspace(
            session,
            shared_file.id,
            workspace.id,
            999,
        )


def test_unknown_workspace_cannot_get_file(session, workspace_members):
    workspace, owner, _, _ = workspace_members
    shared_file = create_valid_record(session, workspace.id, owner.id)

    with pytest.raises(FileWorkspaceNotFoundError):
        get_file_for_workspace(session, shared_file.id, 999, owner.id)


def test_unknown_file_id_is_rejected(session, workspace_members):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(SharedFileNotFoundError):
        get_file_for_workspace(session, 999, workspace.id, owner.id)


def test_other_workspace_id_cannot_read_file(session, workspace_members):
    first_workspace, first_owner, _, _ = workspace_members
    shared_file = create_valid_record(
        session,
        first_workspace.id,
        first_owner.id,
    )
    second_owner = User(display_name="赵六")
    second_workspace = Workspace(name="设计团队", creator=second_owner)
    second_workspace.memberships.append(
        WorkspaceMember(user=second_owner, role="owner")
    )
    session.add(second_workspace)
    session.commit()

    with pytest.raises(SharedFileNotFoundError):
        get_file_for_workspace(
            session,
            shared_file.id,
            second_workspace.id,
            second_owner.id,
        )


def test_correct_file_id_in_workspace_returns_record(
    session,
    workspace_members,
):
    workspace, owner, _, _ = workspace_members
    first = create_valid_record(
        session,
        workspace.id,
        owner.id,
        stored_filename="first.txt",
    )
    second = create_valid_record(
        session,
        workspace.id,
        owner.id,
        stored_filename="second.txt",
    )

    result = get_file_for_workspace(
        session,
        second.id,
        workspace.id,
        owner.id,
    )

    assert result.id == second.id
    assert result.id != first.id


@pytest.fixture
def upload_storage_root(tmp_path):
    return tmp_path / "upload-storage"


def test_owner_can_upload_and_create_record(
    session,
    workspace_members,
    upload_storage_root,
):
    workspace, owner, _, _ = workspace_members

    shared_file = create_shared_file_from_upload(
        session,
        workspace.id,
        owner.id,
        "report.pdf",
        b"%PDF-content",
        upload_storage_root,
    )

    assert shared_file.id is not None


def test_member_can_upload_and_create_record(
    session,
    workspace_members,
    upload_storage_root,
):
    workspace, _, member, _ = workspace_members

    shared_file = create_shared_file_from_upload(
        session,
        workspace.id,
        member.id,
        "notes.txt",
        b"content",
        upload_storage_root,
    )

    assert shared_file.uploaded_by_user_id == member.id


def test_upload_record_fields_match_stored_file(
    session,
    workspace_members,
    upload_storage_root,
):
    workspace, owner, _, _ = workspace_members
    content = b"# document"

    shared_file = create_shared_file_from_upload(
        session,
        workspace.id,
        owner.id,
        " README.MD ",
        content,
        upload_storage_root,
    )
    absolute_path = resolve_storage_path(
        shared_file.relative_path,
        upload_storage_root,
    )

    assert shared_file.original_filename == "README.MD"
    assert shared_file.stored_filename == absolute_path.name
    assert shared_file.size_bytes == absolute_path.stat().st_size
    assert shared_file.size_bytes == len(content)


def test_uploaded_file_content_matches_input(
    session,
    workspace_members,
    upload_storage_root,
):
    workspace, owner, _, _ = workspace_members
    content = b"exact content"

    shared_file = create_shared_file_from_upload(
        session,
        workspace.id,
        owner.id,
        "notes.txt",
        content,
        upload_storage_root,
    )

    assert resolve_storage_path(
        shared_file.relative_path,
        upload_storage_root,
    ).read_bytes() == content


def test_uploaded_record_uses_relative_path(
    session,
    workspace_members,
    upload_storage_root,
):
    workspace, owner, _, _ = workspace_members

    shared_file = create_shared_file_from_upload(
        session,
        workspace.id,
        owner.id,
        "notes.txt",
        b"content",
        upload_storage_root,
    )

    assert shared_file.relative_path.startswith(
        f"workspaces/{workspace.id}/files/"
    )
    assert not PurePosixPath(shared_file.relative_path).is_absolute()


def test_database_model_does_not_store_absolute_path():
    assert "absolute_path" not in SharedFile.__table__.columns


def test_non_member_is_rejected_before_file_write(
    session,
    workspace_members,
    upload_storage_root,
    monkeypatch,
):
    workspace, _, _, non_member = workspace_members
    save_called = False

    def unexpected_save(*args, **kwargs):
        nonlocal save_called
        save_called = True
        raise AssertionError("save should not be called")

    monkeypatch.setattr("src.file_service.save_uploaded_file", unexpected_save)

    with pytest.raises(FileMembershipRequiredError):
        create_shared_file_from_upload(
            session,
            workspace.id,
            non_member.id,
            "notes.txt",
            b"content",
            upload_storage_root,
        )

    assert save_called is False


def test_non_member_upload_creates_no_file_or_record(
    session,
    workspace_members,
    upload_storage_root,
):
    workspace, _, _, non_member = workspace_members

    with pytest.raises(FileMembershipRequiredError):
        create_shared_file_from_upload(
            session,
            workspace.id,
            non_member.id,
            "notes.txt",
            b"content",
            upload_storage_root,
        )

    assert not upload_storage_root.exists()
    assert list(session.scalars(select(SharedFile))) == []


@pytest.mark.parametrize(
    ("workspace_id", "user_id", "expected_error"),
    [
        (999, 1, FileWorkspaceNotFoundError),
        (1, 999, FileUploaderNotFoundError),
    ],
)
def test_unknown_upload_target_creates_nothing(
    session,
    workspace_members,
    upload_storage_root,
    workspace_id,
    user_id,
    expected_error,
):
    workspace, owner, _, _ = workspace_members
    actual_workspace_id = (
        workspace.id if workspace_id == 1 else workspace_id
    )
    actual_user_id = owner.id if user_id == 1 else user_id

    with pytest.raises(expected_error):
        create_shared_file_from_upload(
            session,
            actual_workspace_id,
            actual_user_id,
            "notes.txt",
            b"content",
            upload_storage_root,
        )

    assert not upload_storage_root.exists()
    assert list(session.scalars(select(SharedFile))) == []


@pytest.mark.parametrize(
    ("filename", "content", "expected_error"),
    [
        ("archive.zip", b"content", UnsupportedFileTypeError),
        ("notes.txt", b"", InvalidFileContentError),
    ],
)
def test_invalid_upload_creates_no_database_record(
    session,
    workspace_members,
    upload_storage_root,
    filename,
    content,
    expected_error,
):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(expected_error):
        create_shared_file_from_upload(
            session,
            workspace.id,
            owner.id,
            filename,
            content,
            upload_storage_root,
        )

    assert list(session.scalars(select(SharedFile))) == []


def test_database_failure_removes_saved_file_and_record(
    session,
    workspace_members,
    upload_storage_root,
    monkeypatch,
):
    workspace, owner, _, _ = workspace_members
    saved_path = None

    def failing_create_file_record(**kwargs):
        nonlocal saved_path
        saved_path = resolve_storage_path(
            kwargs["relative_path"],
            upload_storage_root,
        )
        session.rollback()
        raise InvalidFileMetadataError("simulated database failure")

    monkeypatch.setattr(
        "src.file_service.create_file_record",
        failing_create_file_record,
    )

    with pytest.raises(InvalidFileMetadataError):
        create_shared_file_from_upload(
            session,
            workspace.id,
            owner.id,
            "notes.txt",
            b"content",
            upload_storage_root,
        )

    assert saved_path is not None
    assert not saved_path.exists()
    assert saved_path.parent.is_dir()
    assert list(session.scalars(select(SharedFile))) == []


def test_successful_upload_uses_workspace_files_directory(
    session,
    workspace_members,
    upload_storage_root,
):
    workspace, owner, _, _ = workspace_members

    shared_file = create_shared_file_from_upload(
        session,
        workspace.id,
        owner.id,
        "notes.txt",
        b"content",
        upload_storage_root,
    )
    absolute_path = resolve_storage_path(
        shared_file.relative_path,
        upload_storage_root,
    )

    assert absolute_path.parent == (
        upload_storage_root
        / "workspaces"
        / str(workspace.id)
        / "files"
    ).resolve()


def test_different_workspace_uploads_use_different_directories(
    session,
    workspace_members,
    upload_storage_root,
):
    first_workspace, first_owner, _, _ = workspace_members
    second_owner = User(display_name="赵六")
    second_workspace = Workspace(name="设计团队", creator=second_owner)
    second_workspace.memberships.append(
        WorkspaceMember(user=second_owner, role="owner")
    )
    session.add(second_workspace)
    session.commit()

    first_file = create_shared_file_from_upload(
        session,
        first_workspace.id,
        first_owner.id,
        "first.txt",
        b"first",
        upload_storage_root,
    )
    second_file = create_shared_file_from_upload(
        session,
        second_workspace.id,
        second_owner.id,
        "second.txt",
        b"second",
        upload_storage_root,
    )

    first_path = resolve_storage_path(
        first_file.relative_path,
        upload_storage_root,
    )
    second_path = resolve_storage_path(
        second_file.relative_path,
        upload_storage_root,
    )

    assert first_path.parent != second_path.parent


def test_compensation_failure_preserves_both_errors(
    session,
    workspace_members,
    upload_storage_root,
    monkeypatch,
):
    workspace, owner, _, _ = workspace_members
    database_error = InvalidFileMetadataError("database failure")
    cleanup_error = StorageDeleteError("cleanup failure")

    def failing_create_file_record(**kwargs):
        del kwargs
        session.rollback()
        raise database_error

    def failing_delete(*args, **kwargs):
        del args, kwargs
        raise cleanup_error

    monkeypatch.setattr(
        "src.file_service.create_file_record",
        failing_create_file_record,
    )
    monkeypatch.setattr("src.file_service.delete_stored_file", failing_delete)

    with pytest.raises(UploadCompensationError) as error_info:
        create_shared_file_from_upload(
            session,
            workspace.id,
            owner.id,
            "notes.txt",
            b"content",
            upload_storage_root,
        )

    assert error_info.value.database_error is database_error
    assert error_info.value.cleanup_error is cleanup_error
    assert error_info.value.__cause__ is database_error


@pytest.fixture
def deletable_upload(
    session,
    workspace_members,
    upload_storage_root,
):
    workspace, owner, member, non_member = workspace_members
    shared_file = create_shared_file_from_upload(
        session,
        workspace.id,
        owner.id,
        "delete-me.txt",
        b"delete content",
        upload_storage_root,
    )
    absolute_path = resolve_storage_path(
        shared_file.relative_path,
        upload_storage_root,
    )
    return workspace, owner, member, non_member, shared_file, absolute_path


def test_owner_can_delete_shared_file(
    session, deletable_upload, upload_storage_root
):
    workspace, owner, _, _, shared_file, _ = deletable_upload

    result = delete_shared_file(
        session, workspace.id, shared_file.id, owner.id, upload_storage_root
    )

    assert result.file_id == shared_file.id


def test_successful_delete_removes_metadata_and_physical_file(
    session, deletable_upload, upload_storage_root
):
    workspace, owner, _, _, shared_file, absolute_path = deletable_upload
    file_id = shared_file.id

    result = delete_shared_file(
        session, workspace.id, file_id, owner.id, upload_storage_root
    )

    assert session.get(SharedFile, file_id) is None
    assert not absolute_path.exists()
    assert result.metadata_deleted is True
    assert result.stored_file_deleted is True


def test_delete_result_contains_safe_file_information(
    session, deletable_upload, upload_storage_root
):
    workspace, owner, _, _, shared_file, _ = deletable_upload
    file_id = shared_file.id
    original_filename = shared_file.original_filename

    result = delete_shared_file(
        session, workspace.id, file_id, owner.id, upload_storage_root
    )

    assert result.file_id == file_id
    assert result.original_filename == original_filename
    assert not hasattr(result, "relative_path")
    assert not hasattr(result, "absolute_path")
    assert not hasattr(result, "stored_filename")


def test_successful_delete_keeps_parent_directory(
    session, deletable_upload, upload_storage_root
):
    workspace, owner, _, _, shared_file, absolute_path = deletable_upload
    parent_directory = absolute_path.parent

    delete_shared_file(
        session, workspace.id, shared_file.id, owner.id, upload_storage_root
    )

    assert parent_directory.is_dir()


def test_member_cannot_delete_file_or_metadata(
    session, deletable_upload, upload_storage_root
):
    workspace, _, member, _, shared_file, absolute_path = deletable_upload
    file_id = shared_file.id

    with pytest.raises(FileOwnerPermissionRequiredError):
        delete_shared_file(
            session, workspace.id, file_id, member.id, upload_storage_root
        )

    assert session.get(SharedFile, file_id) is not None
    assert absolute_path.exists()


def test_non_member_cannot_delete_shared_file(
    session, deletable_upload, upload_storage_root
):
    workspace, _, _, non_member, shared_file, _ = deletable_upload

    with pytest.raises(FileMembershipRequiredError):
        delete_shared_file(
            session,
            workspace.id,
            shared_file.id,
            non_member.id,
            upload_storage_root,
        )


def test_unknown_user_cannot_delete_shared_file(
    session, deletable_upload, upload_storage_root
):
    workspace, _, _, _, shared_file, _ = deletable_upload

    with pytest.raises(FileUserNotFoundError):
        delete_shared_file(
            session, workspace.id, shared_file.id, 999, upload_storage_root
        )


def test_unknown_workspace_cannot_delete_shared_file(
    session, deletable_upload, upload_storage_root
):
    _, owner, _, _, shared_file, _ = deletable_upload

    with pytest.raises(FileWorkspaceNotFoundError):
        delete_shared_file(
            session, 999, shared_file.id, owner.id, upload_storage_root
        )


def test_unknown_file_id_is_rejected_for_delete(
    session, workspace_members, upload_storage_root
):
    workspace, owner, _, _ = workspace_members

    with pytest.raises(SharedFileNotFoundError):
        delete_shared_file(
            session, workspace.id, 999, owner.id, upload_storage_root
        )


def test_other_workspace_owner_cannot_delete_file(
    session, deletable_upload, upload_storage_root
):
    _, _, _, _, first_file, first_path = deletable_upload
    second_owner = User(display_name="赵六")
    second_workspace = Workspace(name="设计团队", creator=second_owner)
    second_workspace.memberships.append(
        WorkspaceMember(user=second_owner, role="owner")
    )
    session.add(second_workspace)
    session.commit()

    with pytest.raises(SharedFileNotFoundError):
        delete_shared_file(
            session,
            second_workspace.id,
            first_file.id,
            second_owner.id,
            upload_storage_root,
        )

    assert session.get(SharedFile, first_file.id) is not None
    assert first_path.exists()


def test_deleting_one_workspace_file_does_not_affect_another(
    session, deletable_upload, upload_storage_root
):
    first_workspace, first_owner, _, _, first_file, _ = deletable_upload
    second_owner = User(display_name="赵六")
    second_workspace = Workspace(name="设计团队", creator=second_owner)
    second_workspace.memberships.append(
        WorkspaceMember(user=second_owner, role="owner")
    )
    session.add(second_workspace)
    session.commit()
    second_file = create_shared_file_from_upload(
        session,
        second_workspace.id,
        second_owner.id,
        "keep-me.txt",
        b"keep content",
        upload_storage_root,
    )
    second_path = resolve_storage_path(
        second_file.relative_path, upload_storage_root
    )

    delete_shared_file(
        session,
        first_workspace.id,
        first_file.id,
        first_owner.id,
        upload_storage_root,
    )

    assert session.get(SharedFile, second_file.id) is not None
    assert second_path.read_bytes() == b"keep content"


def test_missing_physical_file_still_deletes_metadata(
    session, deletable_upload, upload_storage_root
):
    workspace, owner, _, _, shared_file, absolute_path = deletable_upload
    file_id = shared_file.id
    absolute_path.unlink()

    result = delete_shared_file(
        session, workspace.id, file_id, owner.id, upload_storage_root
    )

    assert session.get(SharedFile, file_id) is None
    assert result.stored_file_deleted is True


def test_database_failure_rolls_back_and_keeps_file(
    session, deletable_upload, upload_storage_root, monkeypatch
):
    workspace, owner, _, _, shared_file, absolute_path = deletable_upload
    file_id = shared_file.id
    rollback_called = False
    cleanup_called = False
    original_rollback = session.rollback

    def track_rollback():
        nonlocal rollback_called
        rollback_called = True
        original_rollback()

    def fail_commit():
        raise SQLAlchemyError("simulated commit failure")

    def unexpected_cleanup(*args, **kwargs):
        nonlocal cleanup_called
        del args, kwargs
        cleanup_called = True

    monkeypatch.setattr(session, "rollback", track_rollback)
    monkeypatch.setattr(session, "commit", fail_commit)
    monkeypatch.setattr(
        "src.file_service.delete_stored_file", unexpected_cleanup
    )

    with pytest.raises(SQLAlchemyError):
        delete_shared_file(
            session, workspace.id, file_id, owner.id, upload_storage_root
        )

    assert rollback_called is True
    assert cleanup_called is False
    assert session.get(SharedFile, file_id) is not None
    assert absolute_path.exists()


def test_cleanup_failure_removes_metadata_and_raises_safe_error(
    session, deletable_upload, upload_storage_root, monkeypatch
):
    workspace, owner, _, _, shared_file, absolute_path = deletable_upload
    file_id = shared_file.id
    original_filename = shared_file.original_filename

    def fail_cleanup(*args, **kwargs):
        del args, kwargs
        raise StorageDeleteError("simulated cleanup failure")

    monkeypatch.setattr("src.file_service.delete_stored_file", fail_cleanup)

    with pytest.raises(FileCleanupError) as error_info:
        delete_shared_file(
            session, workspace.id, file_id, owner.id, upload_storage_root
        )

    error = error_info.value
    assert session.get(SharedFile, file_id) is None
    assert absolute_path.exists()
    assert error.file_id == file_id
    assert error.original_filename == original_filename
    assert not hasattr(error, "relative_path")
    assert not hasattr(error, "absolute_path")
    assert str(absolute_path) not in str(error)
    assert isinstance(error.__cause__, StorageDeleteError)


def test_cleanup_failure_does_not_affect_other_file(
    session, workspace_members, upload_storage_root, monkeypatch
):
    workspace, owner, _, _ = workspace_members
    first_file = create_shared_file_from_upload(
        session,
        workspace.id,
        owner.id,
        "first.txt",
        b"first",
        upload_storage_root,
    )
    second_file = create_shared_file_from_upload(
        session,
        workspace.id,
        owner.id,
        "second.txt",
        b"second",
        upload_storage_root,
    )
    second_path = resolve_storage_path(
        second_file.relative_path, upload_storage_root
    )

    def fail_cleanup(*args, **kwargs):
        del args, kwargs
        raise StorageDeleteError("simulated cleanup failure")

    monkeypatch.setattr("src.file_service.delete_stored_file", fail_cleanup)

    with pytest.raises(FileCleanupError):
        delete_shared_file(
            session,
            workspace.id,
            first_file.id,
            owner.id,
            upload_storage_root,
        )

    assert session.get(SharedFile, second_file.id) is not None
    assert second_path.read_bytes() == b"second"
