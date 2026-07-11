from dataclasses import FrozenInstanceError

import pytest

from src.document_parser import (
    DocumentParseError,
    InvalidDocumentContentError,
    InvalidDocumentParseInputError,
    ParsedDocument,
    ParsedDocumentPage,
    UnsupportedDocumentTypeError,
)


def test_pdf_page_can_be_created():
    page = ParsedDocumentPage(page_number=1, text="Page one")

    assert page.page_number == 1
    assert page.text == "Page one"


def test_logical_text_page_can_be_created():
    page = ParsedDocumentPage(page_number=None, text="# Markdown")

    assert page.page_number is None
    assert page.text == "# Markdown"


def test_empty_page_text_is_allowed():
    page = ParsedDocumentPage(page_number=None, text="")

    assert page.text == ""


@pytest.mark.parametrize("page_number", [0, -1, True, "1"])
def test_invalid_page_number_is_rejected(page_number):
    with pytest.raises(InvalidDocumentParseInputError):
        ParsedDocumentPage(page_number=page_number, text="Page")


def test_non_string_text_is_rejected():
    with pytest.raises(InvalidDocumentParseInputError):
        ParsedDocumentPage(page_number=1, text=b"Page")


def test_document_accepts_page_tuple():
    page = ParsedDocumentPage(page_number=1, text="Page one")

    document = ParsedDocument(pages=(page,))

    assert document.pages == (page,)


def test_document_accepts_empty_tuple():
    document = ParsedDocument(pages=())

    assert document.pages == ()


def test_document_rejects_page_list():
    page = ParsedDocumentPage(page_number=1, text="Page one")

    with pytest.raises(InvalidDocumentParseInputError):
        ParsedDocument(pages=[page])


def test_document_rejects_non_page_tuple_item():
    with pytest.raises(InvalidDocumentParseInputError):
        ParsedDocument(pages=("Page one",))


def test_parsed_document_page_is_immutable():
    page = ParsedDocumentPage(page_number=1, text="Page one")

    with pytest.raises(FrozenInstanceError):
        page.text = "Changed"


def test_parsed_document_is_immutable():
    document = ParsedDocument(pages=())

    with pytest.raises(FrozenInstanceError):
        document.pages = ()


@pytest.mark.parametrize(
    "error_type",
    [
        InvalidDocumentParseInputError,
        UnsupportedDocumentTypeError,
        InvalidDocumentContentError,
    ],
)
def test_document_parse_errors_share_base_class(error_type):
    assert issubclass(error_type, DocumentParseError)
