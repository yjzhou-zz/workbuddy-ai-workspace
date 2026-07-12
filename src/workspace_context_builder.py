"""Build LLM messages from Workspace-scoped context."""

from collections.abc import Sequence
from pathlib import Path

from sqlalchemy.orm import Session

from src.skill_registry import SkillRegistry


class WorkspaceContextBuilderError(Exception):
    """Base error for Workspace context assembly."""


class InvalidContextInputError(WorkspaceContextBuilderError):
    """Raised when context builder input is invalid."""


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
        del session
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

        # 业务边界：校验后的值保持调用方文件顺序，下一阶段再读取上下文。
        del normalized_skill_name, normalized_user_request, validated_file_ids
        raise NotImplementedError(
            "Workspace context assembly is not implemented yet."
        )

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
