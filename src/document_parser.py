from dataclasses import dataclass


class DocumentParseError(Exception):
    """Base error for document parsing operations."""


class InvalidDocumentParseInputError(DocumentParseError):
    """Raised when parser input or result model data is invalid."""


class UnsupportedDocumentTypeError(DocumentParseError):
    """Raised when a document type is not supported."""


class InvalidDocumentContentError(DocumentParseError):
    """Raised when document bytes cannot be parsed as the expected format."""


@dataclass(frozen=True)
class ParsedDocumentPage:
    """An immutable page or logical text unit from a parsed document."""

    page_number: int | None
    text: str

    def __post_init__(self) -> None:
        if self.page_number is not None and (
            isinstance(self.page_number, bool)
            or not isinstance(self.page_number, int)
            or self.page_number <= 0
        ):
            raise InvalidDocumentParseInputError(
                "page_number must be None or a positive integer."
            )
        if not isinstance(self.text, str):
            raise InvalidDocumentParseInputError("text must be a string.")


@dataclass(frozen=True)
class ParsedDocument:
    """An immutable collection of parsed document pages."""

    pages: tuple[ParsedDocumentPage, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.pages, tuple):
            raise InvalidDocumentParseInputError("pages must be a tuple.")
        if not all(
            isinstance(page, ParsedDocumentPage) for page in self.pages
        ):
            raise InvalidDocumentParseInputError(
                "pages must contain only ParsedDocumentPage values."
            )
