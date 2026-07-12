from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from src.skill_loader import SkillDefinition
from src.skill_prompt_compiler import (
    DEFAULT_RUNTIME_SECTIONS,
    CompiledSkillPrompt,
    SkillPromptCompileError,
    SkillPromptCompiler,
)
from src.skill_registry import load_default_skill_registry
from src.token_counter import HeuristicTokenCounter


INSTRUCTIONS = """# Example Skill

## Purpose

Purpose text.

## When to Use

Discovery text.

## Workflow

### Step One

Workflow text.

```markdown
## Fake Heading
```

## Example

Long example.

## Constraints

Constraint text.
"""


class FakeTokenCounter:
    def __init__(self, counts=None):
        self.counts = list(counts or [100, 40])
        self.calls = []

    def count_text(self, text):
        self.calls.append(text)
        return self.counts.pop(0)


def make_skill(instructions=INSTRUCTIONS):
    return SkillDefinition(
        name="example-skill",
        description="Example description.",
        instructions=instructions,
        source_path=Path("unused/SKILL.md"),
    )


def test_default_runtime_sections_are_fixed():
    assert DEFAULT_RUNTIME_SECTIONS == (
        "Purpose",
        "Required Inputs",
        "Workflow",
        "Output Format",
        "Constraints",
    )


def test_compile_keeps_title_selected_sections_and_original_order():
    result = SkillPromptCompiler(FakeTokenCounter()).compile(make_skill())

    assert result.instruction.startswith("# Example Skill")
    assert result.included_sections == ("Purpose", "Workflow", "Constraints")
    assert result.instruction.index("## Purpose") < result.instruction.index("## Workflow")
    assert result.instruction.index("## Workflow") < result.instruction.index("## Constraints")
    assert "Purpose text." in result.instruction
    assert "### Step One" in result.instruction


@pytest.mark.parametrize("excluded", ["## Example", "## When to Use"])
def test_default_compile_excludes_non_runtime_sections(excluded):
    result = SkillPromptCompiler(FakeTokenCounter()).compile(make_skill())

    assert excluded not in result.instruction


def test_custom_sections_follow_document_order_not_configuration_order():
    compiler = SkillPromptCompiler(
        FakeTokenCounter(),
        included_sections=["Constraints", "Purpose"],
    )

    result = compiler.compile(make_skill())

    assert result.included_sections == ("Purpose", "Constraints")


def test_missing_optional_sections_are_skipped():
    result = SkillPromptCompiler(FakeTokenCounter()).compile(make_skill())

    assert "Required Inputs" not in result.included_sections
    assert "Output Format" not in result.included_sections


def test_no_requested_section_fails_without_leaking_body():
    secret = INSTRUCTIONS + "\nSECRET-BODY"

    with pytest.raises(SkillPromptCompileError) as error_info:
        SkillPromptCompiler(
            FakeTokenCounter(), ["Missing"]
        ).compile(make_skill(secret))

    assert "SECRET-BODY" not in str(error_info.value)


@pytest.mark.parametrize(
    ("instructions", "message"),
    [
        ("Plain text\n\n## Purpose\nText", "primary heading"),
        ("# Title\n\nPlain text", "no sections"),
    ],
)
def test_missing_required_markdown_structure_fails(instructions, message):
    with pytest.raises(SkillPromptCompileError, match=message):
        SkillPromptCompiler(FakeTokenCounter()).compile(make_skill(instructions))


def test_third_level_heading_stays_inside_section():
    result = SkillPromptCompiler(FakeTokenCounter()).compile(make_skill())

    assert "### Step One\n\nWorkflow text." in result.instruction


def test_fenced_second_level_heading_is_not_parsed():
    result = SkillPromptCompiler(
        FakeTokenCounter(), ["Workflow", "Fake Heading"]
    ).compile(make_skill())

    assert result.included_sections == ("Workflow",)
    assert "## Fake Heading" in result.instruction


@pytest.mark.parametrize("sections", [[], (), "Purpose", b"Purpose", None])
def test_invalid_section_sequence_is_rejected(sections):
    with pytest.raises(SkillPromptCompileError, match="included_sections"):
        SkillPromptCompiler(FakeTokenCounter(), sections)


@pytest.mark.parametrize("sections", [[""], ["   "], [None], [1]])
def test_invalid_section_name_is_rejected(sections):
    with pytest.raises(SkillPromptCompileError, match="section names"):
        SkillPromptCompiler(FakeTokenCounter(), sections)


def test_section_names_are_stripped_and_duplicates_rejected():
    compiler = SkillPromptCompiler(FakeTokenCounter(), [" Purpose "])
    assert compiler.included_sections == ("Purpose",)

    with pytest.raises(SkillPromptCompileError, match="duplicate"):
        SkillPromptCompiler(FakeTokenCounter(), ["Purpose", " Purpose "])


def test_non_skill_definition_is_rejected():
    with pytest.raises(SkillPromptCompileError, match="SkillDefinition"):
        SkillPromptCompiler(FakeTokenCounter()).compile(object())


def test_injected_counter_receives_original_then_compiled_text():
    counter = FakeTokenCounter([80, 30])
    skill = make_skill()

    result = SkillPromptCompiler(counter).compile(skill)

    assert counter.calls[0] == skill.instructions
    assert counter.calls[1] == result.instruction
    assert (result.original_tokens, result.compiled_tokens) == (80, 30)


def test_compiled_result_metrics_and_immutability():
    result = SkillPromptCompiler(FakeTokenCounter([100, 40])).compile(make_skill())

    assert result.saved_tokens == 60
    assert result.compression_ratio == pytest.approx(0.4)
    with pytest.raises(FrozenInstanceError):
        result.name = "changed"


def test_equal_compiled_and_original_tokens_are_valid():
    result = SkillPromptCompiler(FakeTokenCounter([20, 20])).compile(make_skill())

    assert result.saved_tokens == 0
    assert result.compression_ratio == 1.0


def test_compiled_tokens_above_original_are_rejected():
    with pytest.raises(SkillPromptCompileError, match="must not exceed"):
        SkillPromptCompiler(FakeTokenCounter([20, 21])).compile(make_skill())


@pytest.mark.parametrize("counts", [[-1, 0], [10, -1], [True, 1]])
def test_invalid_counter_result_is_rejected(counts):
    with pytest.raises(SkillPromptCompileError, match="TokenCounter"):
        SkillPromptCompiler(FakeTokenCounter(counts)).compile(make_skill())


def test_input_skill_is_not_modified():
    skill = make_skill()
    original_values = (
        skill.name,
        skill.description,
        skill.instructions,
        skill.source_path,
    )

    SkillPromptCompiler(FakeTokenCounter()).compile(skill)

    assert (
        skill.name,
        skill.description,
        skill.instructions,
        skill.source_path,
    ) == original_values


def test_compiled_result_validation_rejects_invalid_values():
    with pytest.raises(SkillPromptCompileError):
        CompiledSkillPrompt("", "text", ("Purpose",), 2, 1)
    with pytest.raises(SkillPromptCompileError):
        CompiledSkillPrompt("name", "", ("Purpose",), 2, 1)
    with pytest.raises(SkillPromptCompileError):
        CompiledSkillPrompt("name", "text", (), 2, 1)
    with pytest.raises(SkillPromptCompileError):
        CompiledSkillPrompt("name", "text", ("Purpose",), 0, 0)


def test_all_real_skills_compile_and_are_smaller():
    compiler = SkillPromptCompiler(HeuristicTokenCounter())

    results = [
        compiler.compile(skill)
        for skill in load_default_skill_registry().list_skills()
    ]

    assert len(results) == 3
    assert all(result.compiled_tokens < result.original_tokens for result in results)
    assert all("## Example" not in result.instruction for result in results)
