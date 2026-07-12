"""Build LLM messages from Workspace-scoped context."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from src.context_budget import (
    ContextBudget,
    ContextBudgetLimits,
    ContextBudgetReport,
)
from src.document_parser import UnsupportedDocumentTypeError
from src.document_service import parse_shared_pdf
from src.file_service import get_file_for_workspace
from src.skill_registry import SkillRegistry
from src.skill_prompt_compiler import CompiledSkillPrompt, SkillPromptCompiler
from src.storage_service import read_stored_file
from src.system_prompt_service import get_workspace_system_prompt
from src.token_counter import HeuristicTokenCounter
from src.workspace_service import get_workspace_for_user


class WorkspaceContextBuilderError(Exception):
    """Base error for Workspace context assembly."""


class InvalidContextInputError(WorkspaceContextBuilderError):
    """Raised when context builder input is invalid."""


class ContextFileDecodeError(WorkspaceContextBuilderError):
    """Raised when a text context file is not valid UTF-8."""


class WorkspaceContextBudgetExceededError(
    WorkspaceContextBuilderError,
    ValueError,
):
    """Raised when assembled Workspace context exceeds configured limits."""

    def __init__(self, report: ContextBudgetReport) -> None:
        self.report = report
        details = ", ".join(
            f"{item.component} {item.used_tokens}/{item.limit_tokens}"
            for item in report.violations
        )
        super().__init__(f"Workspace context exceeds token budget: {details}")


@dataclass(frozen=True)
class WorkspaceContextBuildResult:
    """Final messages plus safe Skill and budget diagnostics."""

    messages: tuple[dict[str, str], ...]
    compiled_skill: CompiledSkillPrompt
    budget_report: ContextBudgetReport


class WorkspaceContextBuilder:
    """Validate inputs before assembling Workspace context messages."""

    def __init__(
        self,
        skill_registry: SkillRegistry,
        storage_root: str | Path | None = None,
        skill_prompt_compiler: SkillPromptCompiler | None = None,
        context_budget: ContextBudget | None = None,
    ) -> None:
        if not isinstance(skill_registry, SkillRegistry):
            raise InvalidContextInputError(
                "skill_registry must be a SkillRegistry."
            )

        self.skill_registry = skill_registry
        self.storage_root = (
            None if storage_root is None else Path(storage_root)
        )
        token_counter = HeuristicTokenCounter()
        self.skill_prompt_compiler = (
            skill_prompt_compiler
            if skill_prompt_compiler is not None
            else SkillPromptCompiler(token_counter)
        )
        self.context_budget = (
            context_budget
            if context_budget is not None
            else ContextBudget(ContextBudgetLimits(), token_counter)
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
        """Return LLM-compatible messages for existing callers."""
        result = self.build_with_diagnostics(
            session=session,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            skill_name=skill_name,
            selected_file_ids=selected_file_ids,
            user_request=user_request,
        )
        return [dict(message) for message in result.messages]

    def build_with_diagnostics(
        self,
        session: Session,
        workspace_id: int,
        actor_user_id: int,
        skill_name: str,
        selected_file_ids: Sequence[int],
        user_request: str,
    ) -> WorkspaceContextBuildResult:
        """Build messages and return safe compilation and budget diagnostics."""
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

        file_sections = []
        file_contents = []
        for file_id in validated_file_ids:
            file_section, file_content = self._build_file_section(
                session,
                workspace_id,
                actor_user_id,
                file_id,
            )
            file_sections.append(file_section)
            file_contents.append(file_content)

        compiled_skill = self.skill_prompt_compiler.compile(skill)

        workspace_instructions = (
            workspace_prompt.content if workspace_prompt is not None else ""
        )
        system_content = (
            "Workspace Instructions\n\n"
            f"{workspace_instructions}\n\n"
            "Selected Skill Instructions\n\n"
            f"{compiled_skill.instruction}"
        )
        user_content = normalized_user_request
        if file_sections:
            user_content = (
                "Reference Files\n\n"
                + "\n\n".join(file_sections)
                + "\n\nCurrent Task\n\n"
                + normalized_user_request
            )

        messages = (
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_content},
        )
        budget_report = self.context_budget.evaluate(
            workspace_prompt=workspace_instructions,
            skill_instruction=compiled_skill.instruction,
            file_contents=file_contents,
            user_request=normalized_user_request,
            messages=messages,
        )
        if not budget_report.within_budget:
            raise WorkspaceContextBudgetExceededError(budget_report)

        return WorkspaceContextBuildResult(
            messages=messages,
            compiled_skill=compiled_skill,
            budget_report=budget_report,
        )

    def _build_file_section(
        self,
        session: Session,
        workspace_id: int,
        actor_user_id: int,
        file_id: int,
    ) -> tuple[str, str]:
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

        return f"[File: {shared_file.original_filename}]\n{content}", content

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
