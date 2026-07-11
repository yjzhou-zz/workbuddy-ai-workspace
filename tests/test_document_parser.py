from dataclasses import FrozenInstanceError

import fitz
import pytest

from src.document_parser import (
    DocumentParseError,
    InvalidDocumentContentError,
    InvalidDocumentParseInputError,
    ParsedDocument,
    ParsedDocumentPage,
    UnsupportedDocumentTypeError,
    parse_pdf_content,
)


def make_pdf_bytes(page_texts):
    with fitz.open() as document:
        for text in page_texts:
            page = document.new_page()
            if text:
                page.insert_text((72, 72), text)
        return document.tobytes()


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


def test_parse_single_page_pdf_returns_document_and_page():
    result = parse_pdf_content(make_pdf_bytes(["Page one"]))

    assert isinstance(result, ParsedDocument)
    assert len(result.pages) == 1
    assert isinstance(result.pages[0], ParsedDocumentPage)
    assert result.pages[0].page_number == 1
    assert result.pages[0].text == "Page one\n"


def test_parse_multi_page_pdf_preserves_page_numbers_and_order():
    result = parse_pdf_content(
        make_pdf_bytes(["First page", "Second page", "Third page"])
    )

    assert [page.page_number for page in result.pages] == [1, 2, 3]
    assert [page.text for page in result.pages] == [
        "First page\n",
        "Second page\n",
        "Third page\n",
    ]


def test_parse_pdf_preserves_blank_page_with_empty_text():
    result = parse_pdf_content(make_pdf_bytes(["Before", "", "After"]))

    assert len(result.pages) == 3
    assert result.pages[1] == ParsedDocumentPage(page_number=2, text="")


@pytest.mark.parametrize(
    "content",
    [b"", bytearray(b"pdf"), memoryview(b"pdf"), "pdf", None, 1],
)
def test_parse_pdf_rejects_invalid_input(content):
    with pytest.raises(InvalidDocumentParseInputError):
        parse_pdf_content(content)


@pytest.mark.parametrize(
    "content",
    [b"%PDF-1.7\ncorrupt", b"ordinary text content"],
)
def test_parse_pdf_rejects_invalid_pdf_content(content):
    with pytest.raises(InvalidDocumentContentError):
        parse_pdf_content(content)


def test_parse_pdf_result_contains_only_page_data():
    result = parse_pdf_content(make_pdf_bytes(["Content"]))

    assert set(vars(result)) == {"pages"}
    assert set(vars(result.pages[0])) == {"page_number", "text"}
