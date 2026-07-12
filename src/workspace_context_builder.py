"""Build LLM messages from Workspace-scoped context."""

from collections.abc import Sequence
from pathlib import Path

from sqlalchemy.orm import Session

from src.document_parser import UnsupportedDocumentTypeError
from src.document_service import parse_shared_pdf
from src.file_service import get_file_for_workspace
from src.skill_registry import SkillRegistry
from src.storage_service import read_stored_file
from src.system_prompt_service import get_workspace_system_prompt
from src.workspace_service import get_workspace_for_user


class WorkspaceContextBuilderError(Exception):
    """Base error for Workspace context assembly."""


class InvalidContextInputError(WorkspaceContextBuilderError):
    """Raised when context builder input is invalid."""


class ContextFileDecodeError(WorkspaceContextBuilderError):
    """Raised when a text context file is not valid UTF-8."""


class WorkspaceContextBuilder:
    """Validate inputs before assembling Workspace context messages."""

    def __init__(
        self,
        skill_registry: SkillRegistry,
        storage_root: str | Path | None = None,
    ) -> None:
        if not isinstance(skill_registry, SkillRegistry):
            raise InvalidContextInputError(
                "skill_registry must be a SkillRegistry."
            )

        self.skill_registry = skill_registry
        self.storage_root = (
            None if storage_root is None else Path(storage_root)
        )

    def build_messages(
        self,
        session: Session,
        workspace_id: int,
        actor_user_id: int,
        skill_name: str,
        selected_file_ids: Sequence[int],
        user_request: str,
    ) -> list[dict[str, str]]:
        """Validate message inputs; context assembly follows in phase 4.3C."""
        self._validate_positive_id(workspace_id, "workspace_id")
        self._validate_positive_id(actor_user_id, "actor_user_id")
        normalized_skill_name = self._normalize_text(
            skill_name,
            "skill_name",
        )
        normalized_user_request = self._normalize_text(
            user_request,
            "user_request",
        )

        if isinstance(selected_file_ids, str) or not isinstance(
            selected_file_ids,
            Sequence,
        ):
            raise InvalidContextInputError(
                "selected_file_ids must be a non-string Sequence."
            )

        validated_file_ids = []
        seen_file_ids = set()
        for file_id in selected_file_ids:
            self._validate_positive_id(file_id, "file_id")
            if file_id in seen_file_ids:
                raise InvalidContextInputError(
                    "selected_file_ids must not contain duplicates."
                )
            seen_file_ids.add(file_id)
            validated_file_ids.append(file_id)

        # 业务边界：先验证 Workspace 成员，再读取 Workspace 范围内的上下文。
        get_workspace_for_user(session, workspace_id, actor_user_id)
        workspace_prompt = get_workspace_system_prompt(
            session,
            workspace_id,
            actor_user_id,
        )
        skill = self.skill_registry.get(normalized_skill_name)

        workspace_instructions = (
            workspace_prompt.content if workspace_prompt is not None else ""
        )
        system_content = (
            "Workspace Instructions\n\n"
            f"{workspace_instructions}\n\n"
            "Selected Skill Instructions\n\n"
            f"{skill.instructions}"
        )
        user_content = normalized_user_request
        if validated_file_ids:
            file_sections = [
                self._build_file_section(
                    session,
                    workspace_id,
                    actor_user_id,
                    file_id,
                )
                for file_id in validated_file_ids
            ]
            user_content = (
                "Reference Files\n\n"
                + "\n\n".join(file_sections)
                + "\n\nCurrent Task\n\n"
                + normalized_user_request
            )

        return [
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_content},
        ]

    def _build_file_section(
        self,
        session: Session,
        workspace_id: int,
        actor_user_id: int,
        file_id: int,
    ) -> str:
        shared_file = get_file_for_workspace(
            session,
            file_id,
            workspace_id,
            actor_user_id,
        )
        extension = Path(shared_file.original_filename).suffix.lower()

        if extension == ".pdf":
            document = parse_shared_pdf(
                session,
                workspace_id,
                file_id,
                actor_user_id,
                self.storage_root,
            )
            page_texts = [
                page.text.strip()
                for page in sorted(
                    document.pages,
                    key=lambda page: page.page_number,
                )
                if page.text.strip()
            ]
            content = "\n\n".join(page_texts)
        elif extension in {".txt", ".md"}:
            content_bytes = read_stored_file(
                shared_file.relative_path,
                storage_root=self.storage_root,
            )
            try:
                content = content_bytes.decode("utf-8")
            except UnicodeDecodeError as error:
                raise ContextFileDecodeError(
                    f"File is not valid UTF-8: {shared_file.original_filename}"
                ) from error
        else:
            raise UnsupportedDocumentTypeError(
                "Only PDF, TXT, and Markdown context files are supported."
            )

        return f"[File: {shared_file.original_filename}]\n{content}"

    @staticmethod
    def _validate_positive_id(value: int, field_name: str) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise InvalidContextInputError(
                f"{field_name} must be a positive integer."
            )

    @staticmethod
    def _normalize_text(value: str, field_name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise InvalidContextInputError(
                f"{field_name} must be a non-empty string."
            )
        return value.strip()
