from pathlib import Path

from sqlalchemy.orm import Session

from src.document_parser import (
    ParsedDocument,
    UnsupportedDocumentTypeError,
    parse_pdf_content,
)
from src.file_service import get_file_for_workspace
from src.storage_service import read_stored_file


def parse_shared_pdf(
    session: Session,
    workspace_id: int,
    file_id: int,
    requesting_user_id: int,
    storage_root=None,
) -> ParsedDocument:
    """Authorize, safely read, and parse a Workspace PDF."""
    shared_file = get_file_for_workspace(
        session,
        file_id=file_id,
        workspace_id=workspace_id,
        requesting_user_id=requesting_user_id,
    )

    # 授权后仅提取读取所需的普通标量，不向调用方泄露 ORM 或存储路径。
    original_filename = shared_file.original_filename
    relative_path = shared_file.relative_path
    if Path(original_filename).suffix.lower() != ".pdf":
        raise UnsupportedDocumentTypeError(
            "Only PDF documents can be parsed by this service."
        )

    content = read_stored_file(
        relative_path,
        storage_root=storage_root,
    )
    return parse_pdf_content(content)
