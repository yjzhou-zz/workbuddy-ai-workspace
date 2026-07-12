"""Tests for the Agent Skill Registry."""

from pathlib import Path

import pytest

from src.skill_loader import (
    SKILL_FILENAME,
    SkillDefinition,
    SkillLoadError,
)
from src.skill_registry import (
    DEFAULT_SKILLS_ROOT,
    DuplicateSkillError,
    SkillNotFoundError,
    SkillRegistry,
    SkillRegistryError,
    load_default_skill_registry,
)


def make_definition(
    name: str,
    root: Path,
) -> SkillDefinition:
    """Create a valid SkillDefinition for Registry tests."""
    return SkillDefinition(
        name=name,
        description=f"Description for {name}.",
        instructions=f"# {name}\n\nFollow the workflow.",
        source_path=root / name / SKILL_FILENAME,
    )


def write_skill_package(
    root: Path,
    name: str,
    *,
    frontmatter_name: str | None = None,
) -> Path:
    """Create a minimal filesystem Skill package."""
    directory = root / name
    directory.mkdir()

    metadata_name = frontmatter_name or name

    content = (
        "---\n"
        f"name: {metadata_name}\n"
        f"description: Description for {name}.\n"
        "---\n\n"
        f"# {name}\n\n"
        "Follow the workflow.\n"
    )

    (directory / SKILL_FILENAME).write_text(
        content,
        encoding="utf-8",
    )

    return directory


def test_registry_preserves_supplied_order(tmp_path):
    second = make_definition("second-skill", tmp_path)
    first = make_definition("first-skill", tmp_path)

    registry = SkillRegistry([second, first])

    assert registry.list_skills() == (
        second,
        first,
    )


def test_list_skills_returns_tuple(tmp_path):
    registry = SkillRegistry(
        [make_definition("example-skill", tmp_path)]
    )

    assert isinstance(registry.list_skills(), tuple)


def test_registry_length(tmp_path):
    registry = SkillRegistry(
        [
            make_definition("first-skill", tmp_path),
            make_definition("second-skill", tmp_path),
        ]
    )

    assert len(registry) == 2


def test_registry_can_be_empty():
    registry = SkillRegistry([])

    assert registry.list_skills() == ()
    assert len(registry) == 0


def test_get_returns_registered_skill(tmp_path):
    definition = make_definition(
        "example-skill",
        tmp_path,
    )
    registry = SkillRegistry([definition])

    assert registry.get("example-skill") is definition


def test_get_strips_query_name(tmp_path):
    definition = make_definition(
        "example-skill",
        tmp_path,
    )
    registry = SkillRegistry([definition])

    assert registry.get("  example-skill  ") is definition


@pytest.mark.parametrize(
    "name",
    [
        "",
        "   ",
    ],
)
def test_get_rejects_empty_name(name):
    registry = SkillRegistry([])

    with pytest.raises(
        SkillNotFoundError,
        match="must not be empty",
    ):
        registry.get(name)


def test_get_rejects_non_string_name():
    registry = SkillRegistry([])

    with pytest.raises(
        SkillNotFoundError,
        match="must be a string",
    ):
        registry.get(None)


def test_get_rejects_unknown_skill(tmp_path):
    registry = SkillRegistry(
        [make_definition("example-skill", tmp_path)]
    )

    with pytest.raises(
        SkillNotFoundError,
        match="Skill not found: missing-skill",
    ):
        registry.get("missing-skill")


def test_contains_registered_skill(tmp_path):
    registry = SkillRegistry(
        [make_definition("example-skill", tmp_path)]
    )

    assert "example-skill" in registry
    assert " example-skill " in registry
    assert "missing-skill" not in registry
    assert None not in registry


def test_registry_rejects_duplicate_names(tmp_path):
    first = make_definition(
        "example-skill",
        tmp_path,
    )
    second = make_definition(
        "example-skill",
        tmp_path,
    )

    with pytest.raises(
        DuplicateSkillError,
        match="Duplicate Skill name: example-skill",
    ):
        SkillRegistry([first, second])


def test_registry_rejects_non_definition_item():
    with pytest.raises(
        SkillRegistryError,
        match="must be a SkillDefinition",
    ):
        SkillRegistry(["invalid"])


def test_registry_rejects_non_iterable():
    with pytest.raises(
        SkillRegistryError,
        match="must be an iterable",
    ):
        SkillRegistry(None)


def test_from_directory_loads_skill_packages_in_name_order(
    tmp_path,
):
    write_skill_package(tmp_path, "third-skill")
    write_skill_package(tmp_path, "first-skill")
    write_skill_package(tmp_path, "second-skill")

    registry = SkillRegistry.from_directory(tmp_path)

    assert tuple(
        skill.name
        for skill in registry.list_skills()
    ) == (
        "first-skill",
        "second-skill",
        "third-skill",
    )


def test_from_directory_ignores_regular_files(tmp_path):
    write_skill_package(tmp_path, "example-skill")
    (tmp_path / "README.md").write_text(
        "Skill documentation",
        encoding="utf-8",
    )

    registry = SkillRegistry.from_directory(tmp_path)

    assert len(registry) == 1


def test_from_directory_ignores_directory_without_skill_file(
    tmp_path,
):
    write_skill_package(tmp_path, "example-skill")
    (tmp_path / "references").mkdir()

    registry = SkillRegistry.from_directory(tmp_path)

    assert len(registry) == 1


def test_from_directory_rejects_missing_root(tmp_path):
    missing = tmp_path / "missing"

    with pytest.raises(
        SkillRegistryError,
        match="Skills directory does not exist",
    ):
        SkillRegistry.from_directory(missing)


def test_from_directory_rejects_empty_root(tmp_path):
    with pytest.raises(
        SkillRegistryError,
        match="No Skill packages found",
    ):
        SkillRegistry.from_directory(tmp_path)


def test_from_directory_propagates_invalid_skill_error(
    tmp_path,
):
    write_skill_package(
        tmp_path,
        "directory-name",
        frontmatter_name="different-name",
    )

    with pytest.raises(
        SkillLoadError,
        match="directory name must match",
    ):
        SkillRegistry.from_directory(tmp_path)


def test_default_skills_root_points_to_project_skills():
    assert DEFAULT_SKILLS_ROOT.name == "skills"
    assert DEFAULT_SKILLS_ROOT.is_dir()


def test_default_registry_loads_three_project_skills():
    registry = load_default_skill_registry()

    assert len(registry) == 3

    assert tuple(
        skill.name
        for skill in registry.list_skills()
    ) == (
        "document-summary",
        "implementation-planning",
        "requirement-breakdown",
    )


@pytest.mark.parametrize(
    "skill_name",
    [
        "document-summary",
        "implementation-planning",
        "requirement-breakdown",
    ],
)
def test_default_registry_returns_complete_skill(
    skill_name,
):
    registry = load_default_skill_registry()

    definition = registry.get(skill_name)

    assert definition.name == skill_name
    assert definition.description
    assert len(definition.instructions) > 1000
    assert definition.instructions.startswith("# ")
    assert definition.source_path.is_file()