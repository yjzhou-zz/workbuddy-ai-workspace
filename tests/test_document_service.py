import fitz
import pytest
from sqlalchemy.orm import Session

from src.db import create_engine_for_url, initialize_database
from src.document_parser import (
    InvalidDocumentContentError,
    ParsedDocument,
    UnsupportedDocumentTypeError,
)
from src.document_service import parse_shared_pdf
from src.file_service import (
    FileMembershipRequiredError,
    FileUserNotFoundError,
    FileWorkspaceNotFoundError,
    SharedFileNotFoundError,
    create_shared_file_from_upload,
)
from src.models import SharedFile, User, Workspace, WorkspaceMember
from src.storage_service import StoredFileNotFoundError, resolve_storage_path


def make_pdf_bytes(page_texts):
    with fitz.open() as document:
        for text in page_texts:
            page = document.new_page()
            if text:
                page.insert_text((72, 72), text)
        return document.tobytes()


@pytest.fixture
def session(tmp_path):
    database_path = tmp_path / "document_service.db"
    engine = create_engine_for_url(f"sqlite:///{database_path.as_posix()}")
    initialize_database(engine)
    with Session(engine) as database_session:
        yield database_session
    engine.dispose()


@pytest.fixture
def workspace_context(session):
    owner = User(display_name="Owner")
    member = User(display_name="Member")
    non_member = User(display_name="Non-member")
    workspace = Workspace(name="Document Workspace", creator=owner)
    workspace.memberships.extend(
        [
            WorkspaceMember(user=owner, role="owner"),
            WorkspaceMember(user=member, role="member"),
        ]
    )
    session.add_all([workspace, non_member])
    session.commit()
    return workspace, owner, member, non_member


def upload_file(
    session,
    workspace,
    uploader,
    storage_root,
    filename="report.pdf",
    content=None,
):
    if content is None:
        content = make_pdf_bytes(["Workspace PDF"])
    return create_shared_file_from_upload(
        session,
        workspace.id,
        uploader.id,
        filename,
        content,
        storage_root,
    )


def test_owner_can_parse_workspace_pdf(
    session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    shared_file = upload_file(session, workspace, owner, tmp_path)

    result = parse_shared_pdf(
        session, workspace.id, shared_file.id, owner.id, tmp_path
    )

    assert isinstance(result, ParsedDocument)
    assert result.pages[0].page_number == 1
    assert result.pages[0].text == "Workspace PDF\n"


def test_member_can_parse_same_workspace_pdf(
    session, workspace_context, tmp_path
):
    workspace, owner, member, _ = workspace_context
    shared_file = upload_file(
        session,
        workspace,
        owner,
        tmp_path,
        content=make_pdf_bytes(["First", "Second"]),
    )

    result = parse_shared_pdf(
        session, workspace.id, shared_file.id, member.id, tmp_path
    )

    assert [page.page_number for page in result.pages] == [1, 2]
    assert [page.text for page in result.pages] == ["First\n", "Second\n"]


def test_non_member_is_rejected(session, workspace_context, tmp_path):
    workspace, owner, _, non_member = workspace_context
    shared_file = upload_file(session, workspace, owner, tmp_path)

    with pytest.raises(FileMembershipRequiredError):
        parse_shared_pdf(
            session, workspace.id, shared_file.id, non_member.id, tmp_path
        )


def test_unknown_user_is_rejected(session, workspace_context, tmp_path):
    workspace, owner, _, _ = workspace_context
    shared_file = upload_file(session, workspace, owner, tmp_path)

    with pytest.raises(FileUserNotFoundError):
        parse_shared_pdf(
            session, workspace.id, shared_file.id, 999999, tmp_path
        )


def test_unknown_workspace_is_rejected(
    session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    shared_file = upload_file(session, workspace, owner, tmp_path)

    with pytest.raises(FileWorkspaceNotFoundError):
        parse_shared_pdf(
            session, 999999, shared_file.id, owner.id, tmp_path
        )


def test_cross_workspace_file_id_is_rejected(
    session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    shared_file = upload_file(session, workspace, owner, tmp_path)
    second_workspace = Workspace(name="Second Workspace", creator=owner)
    second_workspace.memberships.append(
        WorkspaceMember(user=owner, role="owner")
    )
    session.add(second_workspace)
    session.commit()

    with pytest.raises(SharedFileNotFoundError):
        parse_shared_pdf(
            session,
            second_workspace.id,
            shared_file.id,
            owner.id,
            tmp_path,
        )


@pytest.mark.parametrize("filename", ["notes.txt", "README.md"])
def test_non_pdf_type_is_rejected(
    session, workspace_context, tmp_path, filename
):
    workspace, owner, _, _ = workspace_context
    shared_file = upload_file(
        session, workspace, owner, tmp_path, filename, b"plain content"
    )

    with pytest.raises(UnsupportedDocumentTypeError):
        parse_shared_pdf(
            session, workspace.id, shared_file.id, owner.id, tmp_path
        )


def test_missing_physical_file_keeps_storage_error(
    session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    shared_file = upload_file(session, workspace, owner, tmp_path)
    absolute_path = resolve_storage_path(shared_file.relative_path, tmp_path)
    absolute_path.unlink()

    with pytest.raises(StoredFileNotFoundError):
        parse_shared_pdf(
            session, workspace.id, shared_file.id, owner.id, tmp_path
        )


def test_corrupt_pdf_keeps_parse_error(
    session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    shared_file = upload_file(
        session, workspace, owner, tmp_path, content=b"not a valid PDF"
    )

    with pytest.raises(InvalidDocumentContentError):
        parse_shared_pdf(
            session, workspace.id, shared_file.id, owner.id, tmp_path
        )


def test_result_does_not_expose_orm_or_storage_details(
    session, workspace_context, tmp_path
):
    workspace, owner, _, _ = workspace_context
    shared_file = upload_file(session, workspace, owner, tmp_path)

    result = parse_shared_pdf(
        session, workspace.id, shared_file.id, owner.id, tmp_path
    )

    assert not isinstance(result, SharedFile)
    assert set(vars(result)) == {"pages"}
    result_values = repr(result)
    assert shared_file.relative_path not in result_values
    assert shared_file.stored_filename not in result_values
    assert str(tmp_path.resolve()) not in result_values
