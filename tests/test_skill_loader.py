"""Tests for filesystem-based Agent Skill loading."""

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from src.skill_loader import (
    SKILL_FILENAME,
    SkillDefinition,
    SkillLoadError,
    load_skill,
)


def write_skill(
    root: Path,
    *,
    directory_name: str = "example-skill",
    frontmatter: str | None = None,
    instructions: str = "# Example Skill\n\nFollow the workflow.",
    encoding: str = "utf-8",
) -> Path:
    """Create a temporary Skill package for testing."""
    directory = root / directory_name
    directory.mkdir()

    if frontmatter is None:
        frontmatter = (
            f"name: {directory_name}\n"
            "description: A valid test Skill."
        )

    content = (
        "---\n"
        f"{frontmatter}\n"
        "---\n\n"
        f"{instructions}\n"
    )

    (directory / SKILL_FILENAME).write_text(
        content,
        encoding=encoding,
    )
    return directory


def test_skill_definition_normalizes_fields(tmp_path):
    definition = SkillDefinition(
        name=" example-skill ",
        description=" A useful Skill. ",
        instructions=" # Example Skill ",
        source_path=tmp_path / "SKILL.md",
    )

    assert definition.name == "example-skill"
    assert definition.description == "A useful Skill."
    assert definition.instructions == "# Example Skill"
    assert definition.source_path == tmp_path / "SKILL.md"


def test_skill_definition_is_frozen(tmp_path):
    definition = SkillDefinition(
        name="example-skill",
        description="A useful Skill.",
        instructions="# Example Skill",
        source_path=tmp_path / "SKILL.md",
    )

    with pytest.raises(FrozenInstanceError):
        definition.name = "changed-skill"


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("name", ""),
        ("name", "   "),
        ("description", ""),
        ("description", "   "),
        ("instructions", ""),
        ("instructions", "   "),
    ],
)
def test_skill_definition_rejects_empty_text(
    tmp_path,
    field_name,
    value,
):
    values = {
        "name": "example-skill",
        "description": "A useful Skill.",
        "instructions": "# Example Skill",
        "source_path": tmp_path / "SKILL.md",
    }
    values[field_name] = value

    with pytest.raises(
        SkillLoadError,
        match=f"{field_name} must not be empty",
    ):
        SkillDefinition(**values)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("name", None),
        ("description", 123),
        ("instructions", ["invalid"]),
    ],
)
def test_skill_definition_rejects_non_string_fields(
    tmp_path,
    field_name,
    value,
):
    values = {
        "name": "example-skill",
        "description": "A useful Skill.",
        "instructions": "# Example Skill",
        "source_path": tmp_path / "SKILL.md",
    }
    values[field_name] = value

    with pytest.raises(
        SkillLoadError,
        match=f"{field_name} must be a string",
    ):
        SkillDefinition(**values)


@pytest.mark.parametrize(
    "name",
    [
        "Example-skill",
        "example_skill",
        "example skill",
        "-example-skill",
        "example-skill-",
        "example--skill",
    ],
)
def test_skill_definition_rejects_invalid_names(
    tmp_path,
    name,
):
    with pytest.raises(
        SkillLoadError,
        match="lowercase letters",
    ):
        SkillDefinition(
            name=name,
            description="A useful Skill.",
            instructions="# Example Skill",
            source_path=tmp_path / "SKILL.md",
        )


def test_skill_definition_rejects_name_over_64_characters(
    tmp_path,
):
    with pytest.raises(
        SkillLoadError,
        match="must not exceed 64 characters",
    ):
        SkillDefinition(
            name="a" * 65,
            description="A useful Skill.",
            instructions="# Example Skill",
            source_path=tmp_path / "SKILL.md",
        )


def test_skill_definition_rejects_invalid_source_path():
    with pytest.raises(
        SkillLoadError,
        match="source_path must be path-like",
    ):
        SkillDefinition(
            name="example-skill",
            description="A useful Skill.",
            instructions="# Example Skill",
            source_path=123,
        )


def test_load_skill_reads_valid_package(tmp_path):
    directory = write_skill(tmp_path)

    definition = load_skill(directory)

    assert definition.name == "example-skill"
    assert definition.description == "A valid test Skill."
    assert definition.instructions.startswith("# Example Skill")
    assert definition.source_path == directory / SKILL_FILENAME


def test_load_skill_accepts_string_path(tmp_path):
    directory = write_skill(tmp_path)

    definition = load_skill(str(directory))

    assert definition.name == "example-skill"


def test_load_skill_accepts_utf8_bom(tmp_path):
    directory = write_skill(
        tmp_path,
        encoding="utf-8-sig",
    )

    definition = load_skill(directory)

    assert definition.name == "example-skill"


def test_load_skill_accepts_crlf_line_endings(tmp_path):
    directory = tmp_path / "example-skill"
    directory.mkdir()

    content = (
        "---\r\n"
        "name: example-skill\r\n"
        "description: A valid test Skill.\r\n"
        "---\r\n"
        "\r\n"
        "# Example Skill\r\n"
        "\r\n"
        "Follow the workflow.\r\n"
    )

    (directory / SKILL_FILENAME).write_bytes(
        content.encode("utf-8")
    )

    definition = load_skill(directory)

    assert definition.name == "example-skill"
    assert definition.instructions.startswith("# Example Skill")


def test_load_skill_rejects_missing_directory(tmp_path):
    missing = tmp_path / "missing-skill"

    with pytest.raises(
        SkillLoadError,
        match="Skill directory does not exist",
    ):
        load_skill(missing)


def test_load_skill_rejects_missing_skill_file(tmp_path):
    directory = tmp_path / "example-skill"
    directory.mkdir()

    with pytest.raises(
        SkillLoadError,
        match="Skill file does not exist",
    ):
        load_skill(directory)


def test_load_skill_rejects_missing_frontmatter(tmp_path):
    directory = tmp_path / "example-skill"
    directory.mkdir()

    (directory / SKILL_FILENAME).write_text(
        "# Example Skill\n",
        encoding="utf-8",
    )

    with pytest.raises(
        SkillLoadError,
        match="must start with YAML frontmatter",
    ):
        load_skill(directory)


def test_load_skill_rejects_unclosed_frontmatter(tmp_path):
    directory = tmp_path / "example-skill"
    directory.mkdir()

    (directory / SKILL_FILENAME).write_text(
        "---\n"
        "name: example-skill\n"
        "description: A valid test Skill.\n"
        "# Example Skill\n",
        encoding="utf-8",
    )

    with pytest.raises(
        SkillLoadError,
        match="frontmatter is not properly closed",
    ):
        load_skill(directory)


def test_load_skill_rejects_invalid_yaml(tmp_path):
    directory = write_skill(
        tmp_path,
        frontmatter=(
            "name: example-skill\n"
            "description: [invalid"
        ),
    )

    with pytest.raises(
        SkillLoadError,
        match="invalid YAML frontmatter",
    ):
        load_skill(directory)


@pytest.mark.parametrize(
    "frontmatter",
    [
        "- name\n- description",
        "plain text",
        "42",
    ],
)
def test_load_skill_rejects_non_mapping_frontmatter(
    tmp_path,
    frontmatter,
):
    directory = write_skill(
        tmp_path,
        frontmatter=frontmatter,
    )

    with pytest.raises(
        SkillLoadError,
        match="frontmatter must be a YAML mapping",
    ):
        load_skill(directory)


def test_load_skill_rejects_missing_name(tmp_path):
    directory = write_skill(
        tmp_path,
        frontmatter="description: A valid test Skill.",
    )

    with pytest.raises(
        SkillLoadError,
        match="name must be a string",
    ):
        load_skill(directory)


def test_load_skill_rejects_missing_description(tmp_path):
    directory = write_skill(
        tmp_path,
        frontmatter="name: example-skill",
    )

    with pytest.raises(
        SkillLoadError,
        match="description must be a string",
    ):
        load_skill(directory)


def test_load_skill_rejects_empty_instructions(tmp_path):
    directory = write_skill(
        tmp_path,
        instructions="   ",
    )

    with pytest.raises(
        SkillLoadError,
        match="instructions must not be empty",
    ):
        load_skill(directory)


def test_load_skill_rejects_directory_name_mismatch(tmp_path):
    directory = write_skill(
        tmp_path,
        directory_name="directory-name",
        frontmatter=(
            "name: different-name\n"
            "description: A valid test Skill."
        ),
    )

    with pytest.raises(
        SkillLoadError,
        match="directory name must match",
    ):
        load_skill(directory)


@pytest.mark.parametrize(
    "skill_name",
    [
        "requirement-breakdown",
        "implementation-planning",
        "document-summary",
    ],
)
def test_real_project_skills_load_successfully(skill_name):
    definition = load_skill(
        Path("skills") / skill_name
    )

    assert definition.name == skill_name
    assert definition.description
    assert definition.instructions.startswith("# ")
    assert len(definition.instructions) > 1000
    assert definition.source_path == (
        Path("skills") / skill_name / SKILL_FILENAME
    )