"""Compile full Skill instructions into concise runtime prompts."""

from collections.abc import Sequence
from dataclasses import dataclass
import re

from src.skill_loader import SkillDefinition
from src.token_counter import TokenCounter


DEFAULT_RUNTIME_SECTIONS = (
    "Purpose",
    "Required Inputs",
    "Workflow",
    "Output Format",
    "Constraints",
)

_PRIMARY_HEADING_PATTERN = re.compile(r"^#\s+(.+?)\s*$")
_SECTION_HEADING_PATTERN = re.compile(r"^##\s+(.+?)\s*$")
_FENCE_PATTERN = re.compile(r"^\s*`{3,}")


class SkillPromptCompileError(ValueError):
    """Raised when Skill instructions cannot be compiled safely."""


@dataclass(frozen=True)
class CompiledSkillPrompt:
    """Immutable compiled Skill prompt and numeric compression metadata."""

    name: str
    instruction: str
    included_sections: tuple[str, ...]
    original_tokens: int
    compiled_tokens: int

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise SkillPromptCompileError("name must be a non-empty string")
        if not isinstance(self.instruction, str) or not self.instruction.strip():
            raise SkillPromptCompileError(
                "instruction must be a non-empty string"
            )
        if not isinstance(self.included_sections, tuple) or not (
            self.included_sections
        ):
            raise SkillPromptCompileError(
                "included_sections must be a non-empty tuple"
            )
        for section in self.included_sections:
            if not isinstance(section, str) or not section.strip():
                raise SkillPromptCompileError(
                    "included_sections must contain non-empty strings"
                )
        self._validate_token_count(self.original_tokens, "original_tokens")
        self._validate_token_count(self.compiled_tokens, "compiled_tokens")
        if self.original_tokens == 0:
            raise SkillPromptCompileError("original_tokens must be greater than 0")
        if self.compiled_tokens > self.original_tokens:
            raise SkillPromptCompileError(
                "compiled_tokens must not exceed original_tokens"
            )

    @property
    def saved_tokens(self) -> int:
        """Return the estimated tokens removed by compilation."""
        return self.original_tokens - self.compiled_tokens

    @property
    def compression_ratio(self) -> float:
        """Return compiled tokens divided by original tokens."""
        return self.compiled_tokens / self.original_tokens

    @staticmethod
    def _validate_token_count(value: int, field_name: str) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise SkillPromptCompileError(
                f"{field_name} must be a non-negative integer"
            )


class SkillPromptCompiler:
    """Select runtime Markdown sections using an injected TokenCounter."""

    def __init__(
        self,
        token_counter: TokenCounter,
        included_sections: Sequence[str] = DEFAULT_RUNTIME_SECTIONS,
    ) -> None:
        if not callable(getattr(token_counter, "count_text", None)):
            raise SkillPromptCompileError(
                "token_counter must implement count_text"
            )
        if isinstance(included_sections, (str, bytes)) or not isinstance(
            included_sections,
            Sequence,
        ):
            raise SkillPromptCompileError(
                "included_sections must be a non-string sequence"
            )
        normalized_sections = []
        for section in included_sections:
            if not isinstance(section, str) or not section.strip():
                raise SkillPromptCompileError(
                    "section names must be non-empty strings"
                )
            normalized_section = section.strip()
            if normalized_section in normalized_sections:
                raise SkillPromptCompileError(
                    f"duplicate section name: {normalized_section}"
                )
            normalized_sections.append(normalized_section)
        if not normalized_sections:
            raise SkillPromptCompileError(
                "included_sections must not be empty"
            )

        self.token_counter = token_counter
        self.included_sections = tuple(normalized_sections)

    def compile(self, skill: SkillDefinition) -> CompiledSkillPrompt:
        """Compile selected second-level sections in original document order."""
        if not isinstance(skill, SkillDefinition):
            raise SkillPromptCompileError("skill must be a SkillDefinition")

        primary_heading, sections = self._parse_markdown(skill.instructions)
        selected_names = set(self.included_sections)
        selected_sections = [
            (name, lines) for name, lines in sections if name in selected_names
        ]
        if not selected_sections:
            raise SkillPromptCompileError(
                "Skill contains none of the requested runtime sections"
            )

        compiled_parts = [primary_heading]
        included_names = []
        for name, lines in selected_sections:
            section_text = "\n".join(lines).strip()
            compiled_parts.append(f"## {name}")
            if section_text:
                compiled_parts.append(section_text)
            included_names.append(name)
        compiled_instruction = "\n\n".join(compiled_parts).strip()
        if not compiled_instruction:
            raise SkillPromptCompileError("compiled Skill instruction is empty")

        original_tokens = self.token_counter.count_text(skill.instructions)
        compiled_tokens = self.token_counter.count_text(compiled_instruction)
        for value, field_name in (
            (original_tokens, "original_tokens"),
            (compiled_tokens, "compiled_tokens"),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise SkillPromptCompileError(
                    f"TokenCounter returned invalid {field_name}"
                )
        if original_tokens == 0:
            raise SkillPromptCompileError(
                "TokenCounter returned zero original_tokens"
            )
        if compiled_tokens > original_tokens:
            raise SkillPromptCompileError(
                "compiled_tokens must not exceed original_tokens"
            )

        return CompiledSkillPrompt(
            name=skill.name,
            instruction=compiled_instruction,
            included_sections=tuple(included_names),
            original_tokens=original_tokens,
            compiled_tokens=compiled_tokens,
        )

    @staticmethod
    def _parse_markdown(
        instructions: str,
    ) -> tuple[str, list[tuple[str, list[str]]]]:
        primary_heading = None
        sections = []
        current_name = None
        current_lines = []
        inside_fence = False

        for line in instructions.replace("\r\n", "\n").split("\n"):
            if _FENCE_PATTERN.match(line):
                inside_fence = not inside_fence

            if not inside_fence:
                primary_match = _PRIMARY_HEADING_PATTERN.match(line)
                if primary_match and primary_heading is None:
                    primary_heading = f"# {primary_match.group(1).strip()}"

                section_match = _SECTION_HEADING_PATTERN.match(line)
                if section_match:
                    if current_name is not None:
                        sections.append((current_name, current_lines))
                    current_name = section_match.group(1).strip()
                    current_lines = []
                    continue

            if current_name is not None:
                current_lines.append(line)

        if current_name is not None:
            sections.append((current_name, current_lines))
        if primary_heading is None:
            raise SkillPromptCompileError("Skill instruction has no primary heading")
        if not sections:
            raise SkillPromptCompileError("Skill instruction has no sections")
        return primary_heading, sections
