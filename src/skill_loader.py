"""Load and validate filesystem-based Agent Skill definitions."""

from dataclasses import dataclass
from pathlib import Path
import re

import yaml


SKILL_FILENAME = "SKILL.md"

_SKILL_NAME_PATTERN = re.compile(
    r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
)


class SkillLoadError(ValueError):
    """Raised when a Skill package cannot be loaded or validated."""


@dataclass(frozen=True)
class SkillDefinition:
    """A validated instruction-only Agent Skill."""

    name: str
    description: str
    instructions: str
    source_path: Path

    def __post_init__(self) -> None:
        """Normalize and validate the Skill definition."""
        for field_name in (
            "name",
            "description",
            "instructions",
        ):
            value = getattr(self, field_name)

            if not isinstance(value, str):
                raise SkillLoadError(
                    f"{field_name} must be a string"
                )

            normalized_value = value.strip()
            if not normalized_value:
                raise SkillLoadError(
                    f"{field_name} must not be empty"
                )

            object.__setattr__(
                self,
                field_name,
                normalized_value,
            )

        if len(self.name) > 64:
            raise SkillLoadError(
                "Skill name must not exceed 64 characters"
            )

        if _SKILL_NAME_PATTERN.fullmatch(self.name) is None:
            raise SkillLoadError(
                "Skill name must contain only lowercase letters, "
                "numbers, and single hyphens"
            )

        try:
            normalized_path = Path(self.source_path)
        except TypeError as error:
            raise SkillLoadError(
                "source_path must be path-like"
            ) from error

        object.__setattr__(
            self,
            "source_path",
            normalized_path,
        )


def load_skill(
    skill_directory: Path | str,
) -> SkillDefinition:
    """Load one Skill package from a directory containing SKILL.md."""
    directory = Path(skill_directory)

    if not directory.is_dir():
        raise SkillLoadError(
            f"Skill directory does not exist: {directory}"
        )

    skill_file = directory / SKILL_FILENAME
    if not skill_file.is_file():
        raise SkillLoadError(
            f"Skill file does not exist: {skill_file}"
        )

    try:
        text = skill_file.read_text(
            encoding="utf-8-sig"
        )
    except (OSError, UnicodeError) as error:
        raise SkillLoadError(
            f"Failed to read Skill file: {skill_file}"
        ) from error

    text = text.replace("\r\n", "\n")

    if not text.startswith("---\n"):
        raise SkillLoadError(
            "SKILL.md must start with YAML frontmatter"
        )

    closing_marker = text.find("\n---\n", 4)
    if closing_marker == -1:
        raise SkillLoadError(
            "SKILL.md frontmatter is not properly closed"
        )

    frontmatter_text = text[4:closing_marker]
    instructions = text[
        closing_marker + len("\n---\n"):
    ].strip()

    try:
        metadata = yaml.safe_load(frontmatter_text)
    except yaml.YAMLError as error:
        raise SkillLoadError(
            "SKILL.md contains invalid YAML frontmatter"
        ) from error

    if not isinstance(metadata, dict):
        raise SkillLoadError(
            "SKILL.md frontmatter must be a YAML mapping"
        )

    definition = SkillDefinition(
        name=metadata.get("name"),
        description=metadata.get("description"),
        instructions=instructions,
        source_path=skill_file,
    )

    if directory.name != definition.name:
        raise SkillLoadError(
            "Skill directory name must match frontmatter name: "
            f"{directory.name!r} != {definition.name!r}"
        )

    return definition