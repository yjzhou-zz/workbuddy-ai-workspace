from pathlib import PurePosixPath

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database
from src.file_service import (
    FileMembershipRequiredError,
    FileUploaderNotFoundError,
    FileUserNotFoundError,
    FileWorkspaceNotFoundError,
    InvalidFileMetadataError,
    SharedFileNotFoundError,
    UploadCompensationError,
    create_file_record,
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
