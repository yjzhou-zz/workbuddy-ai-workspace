from pathlib import Path

import pytest

from src.skill_registry import SkillRegistry
from src.workspace_context_builder import (
    InvalidContextInputError,
    WorkspaceContextBuilder,
    WorkspaceContextBuilderError,
)


@pytest.fixture
def registry():
    return SkillRegistry([])


@pytest.fixture
def builder(registry):
    return WorkspaceContextBuilder(registry)


def build(builder, **changes):
    arguments = {
        "session": object(),
        "workspace_id": 1,
        "actor_user_id": 2,
        "skill_name": "  example-skill  ",
        "selected_file_ids": [3, 1, 2],
        "user_request": "  Summarize these files.  ",
    }
    arguments.update(changes)
    return builder.build_messages(**arguments)


def test_valid_construction_preserves_dependencies(registry):
    builder = WorkspaceContextBuilder(registry)

    assert builder.skill_registry is registry
    assert builder.storage_root is None
    assert issubclass(InvalidContextInputError, WorkspaceContextBuilderError)


def test_invalid_registry_is_rejected():
    with pytest.raises(InvalidContextInputError, match="skill_registry"):
        WorkspaceContextBuilder(object())


def test_storage_root_is_converted_to_path(registry):
    builder = WorkspaceContextBuilder(registry, "custom-storage")

    assert builder.storage_root == Path("custom-storage")


@pytest.mark.parametrize("field_name", ["workspace_id", "actor_user_id"])
@pytest.mark.parametrize("value", [0, -1, True, False, 1.5, "1", None])
def test_invalid_actor_or_workspace_id_is_rejected(
    builder,
    field_name,
    value,
):
    with pytest.raises(InvalidContextInputError, match=field_name):
        build(builder, **{field_name: value})


@pytest.mark.parametrize("value", ["", "   ", None, 1])
def test_empty_or_invalid_skill_name_is_rejected(builder, value):
    with pytest.raises(InvalidContextInputError, match="skill_name"):
        build(builder, skill_name=value)


@pytest.mark.parametrize("value", ["", "   ", None, 1])
def test_empty_or_invalid_user_request_is_rejected(builder, value):
    with pytest.raises(InvalidContextInputError, match="user_request"):
        build(builder, user_request=value)


@pytest.mark.parametrize("value", [None, 1, {1, 2}, (item for item in [1])])
def test_non_sequence_file_ids_are_rejected(builder, value):
    with pytest.raises(InvalidContextInputError, match="selected_file_ids"):
        build(builder, selected_file_ids=value)


def test_string_file_ids_are_rejected(builder):
    with pytest.raises(InvalidContextInputError, match="selected_file_ids"):
        build(builder, selected_file_ids="123")


@pytest.mark.parametrize("file_id", ["1", 1.5, None, 0, -1, True, False])
def test_invalid_file_id_is_rejected(builder, file_id):
    with pytest.raises(InvalidContextInputError, match="file_id"):
        build(builder, selected_file_ids=[file_id])


def test_duplicate_file_id_is_rejected(builder):
    with pytest.raises(InvalidContextInputError, match="duplicates"):
        build(builder, selected_file_ids=[3, 1, 3])


def test_empty_file_list_is_allowed_and_reaches_not_implemented(builder):
    with pytest.raises(NotImplementedError):
        build(builder, selected_file_ids=[])


def test_valid_inputs_in_original_file_order_reach_not_implemented(builder):
    with pytest.raises(NotImplementedError, match="not implemented"):
        build(builder, selected_file_ids=[3, 1, 2])
