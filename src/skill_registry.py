"""Registry for validated filesystem-based Agent Skills."""

from collections.abc import Iterable
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from src.skill_loader import (
    SKILL_FILENAME,
    SkillDefinition,
    load_skill,
)


DEFAULT_SKILLS_ROOT = (
    Path(__file__).resolve().parents[1] / "skills"
)


class SkillRegistryError(ValueError):
    """Raised when a Skill Registry cannot be created."""


class DuplicateSkillError(SkillRegistryError):
    """Raised when multiple Skills use the same name."""


class SkillNotFoundError(LookupError):
    """Raised when a requested Skill is not registered."""


class SkillRegistry:
    """An immutable collection of validated Agent Skills."""

    def __init__(
        self,
        skills: Iterable[SkillDefinition],
    ) -> None:
        try:
            loaded_skills = tuple(skills)
        except TypeError as error:
            raise SkillRegistryError(
                "skills must be an iterable of SkillDefinition objects"
            ) from error

        skills_by_name: dict[str, SkillDefinition] = {}

        for index, skill in enumerate(loaded_skills):
            if not isinstance(skill, SkillDefinition):
                raise SkillRegistryError(
                    "Registry item at index "
                    f"{index} must be a SkillDefinition"
                )

            if skill.name in skills_by_name:
                raise DuplicateSkillError(
                    f"Duplicate Skill name: {skill.name}"
                )

            skills_by_name[skill.name] = skill

        self._skills = loaded_skills
        self._skills_by_name: Mapping[
            str,
            SkillDefinition,
        ] = MappingProxyType(skills_by_name)

    @classmethod
    def from_directory(
        cls,
        skills_root: Path | str,
    ) -> "SkillRegistry":
        """Load all immediate Skill packages under a directory."""
        root = Path(skills_root)

        if not root.is_dir():
            raise SkillRegistryError(
                f"Skills directory does not exist: {root}"
            )

        try:
            skill_directories = sorted(
                (
                    path
                    for path in root.iterdir()
                    if path.is_dir()
                    and (path / SKILL_FILENAME).is_file()
                ),
                key=lambda path: path.name,
            )
        except OSError as error:
            raise SkillRegistryError(
                f"Failed to inspect Skills directory: {root}"
            ) from error

        if not skill_directories:
            raise SkillRegistryError(
                f"No Skill packages found in: {root}"
            )

        definitions = tuple(
            load_skill(directory)
            for directory in skill_directories
        )

        return cls(definitions)

    def list_skills(self) -> tuple[SkillDefinition, ...]:
        """Return registered Skills in stable order."""
        return self._skills

    def get(self, name: str) -> SkillDefinition:
        """Return one Skill by its stable name."""
        if not isinstance(name, str):
            raise SkillNotFoundError(
                "Skill name must be a string"
            )

        normalized_name = name.strip()
        if not normalized_name:
            raise SkillNotFoundError(
                "Skill name must not be empty"
            )

        try:
            return self._skills_by_name[normalized_name]
        except KeyError as error:
            raise SkillNotFoundError(
                f"Skill not found: {normalized_name}"
            ) from error

    def __len__(self) -> int:
        """Return the number of registered Skills."""
        return len(self._skills)

    def __contains__(self, name: object) -> bool:
        """Return whether a Skill name is registered."""
        return (
            isinstance(name, str)
            and name.strip() in self._skills_by_name
        )


def load_default_skill_registry() -> SkillRegistry:
    """Load the project's built-in Agent Skills."""
    return SkillRegistry.from_directory(
        DEFAULT_SKILLS_ROOT
    )