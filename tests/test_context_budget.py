from dataclasses import FrozenInstanceError, fields

import pytest

from src.context_budget import (
    BudgetViolation,
    ContextBudget,
    ContextBudgetError,
    ContextBudgetLimits,
)


class FakeTokenCounter:
    def __init__(self, text_counts=None, message_count=0):
        self.text_counts = text_counts or {}
        self.message_count = message_count
        self.text_calls = []
        self.message_calls = []

    def count_text(self, text):
        self.text_calls.append(text)
        return self.text_counts.get(text, 0)

    def count_messages(self, messages):
        self.message_calls.append(messages)
        return self.message_count


def evaluate(counter, limits=None, **changes):
    arguments = {
        "workspace_prompt": "workspace",
        "skill_instruction": "skill",
        "file_contents": ["file-a", "file-b"],
        "user_request": "request",
        "messages": [{"role": "user", "content": "request"}],
    }
    arguments.update(changes)
    return ContextBudget(limits or ContextBudgetLimits(), counter).evaluate(
        **arguments
    )


def test_default_limits_and_max_input_tokens():
    limits = ContextBudgetLimits()

    assert limits.max_context_tokens == 18000
    assert limits.reserved_output_tokens == 2048
    assert limits.max_input_tokens == 15952
    assert limits.max_workspace_prompt_tokens == 2000
    assert limits.max_skill_tokens == 3000
    assert limits.max_file_tokens == 9000
    assert limits.max_user_request_tokens == 1500


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("max_context_tokens", 0),
        ("max_context_tokens", -1),
        ("max_context_tokens", True),
        ("max_context_tokens", 1.5),
        ("reserved_output_tokens", -1),
        ("reserved_output_tokens", False),
        ("max_workspace_prompt_tokens", -1),
        ("max_skill_tokens", True),
        ("max_file_tokens", -1),
        ("max_user_request_tokens", "1"),
    ],
)
def test_invalid_limit_values_are_rejected(field_name, value):
    with pytest.raises(ContextBudgetError, match=field_name):
        ContextBudgetLimits(**{field_name: value})


@pytest.mark.parametrize("reserved", [10, 11])
def test_reserved_output_must_be_less_than_context(reserved):
    with pytest.raises(ContextBudgetError, match="less than"):
        ContextBudgetLimits(max_context_tokens=10, reserved_output_tokens=reserved)


def test_limits_and_violations_are_frozen_and_violation_is_validated():
    limits = ContextBudgetLimits()
    violation = BudgetViolation("files", 2, 1)

    with pytest.raises(FrozenInstanceError):
        limits.max_file_tokens = 1
    with pytest.raises(FrozenInstanceError):
        violation.used_tokens = 3
    with pytest.raises(ContextBudgetError, match="component"):
        BudgetViolation("unknown", 2, 1)
    with pytest.raises(ContextBudgetError, match="used_tokens"):
        BudgetViolation("files", True, 1)


def test_normal_report_has_no_violations_and_uses_injected_counter():
    counter = FakeTokenCounter(
        {"workspace": 2, "skill": 3, "file-a": 4, "file-b": 5, "request": 6},
        message_count=30,
    )

    report = evaluate(counter)

    assert (report.workspace_prompt_tokens, report.skill_tokens) == (2, 3)
    assert (report.file_tokens, report.user_request_tokens) == (9, 6)
    assert report.total_input_tokens == 30
    assert report.within_budget is True
    assert report.violations == ()
    assert counter.text_calls == ["workspace", "skill", "file-a", "file-b", "request"]
    assert counter.message_calls == [[{"role": "user", "content": "request"}]]


@pytest.mark.parametrize(
    ("counts", "message_count", "component"),
    [
        ({"workspace": 3}, 0, "workspace_prompt"),
        ({"skill": 3}, 0, "skill"),
        ({"file-a": 2, "file-b": 1}, 0, "files"),
        ({"request": 3}, 0, "user_request"),
        ({}, 9, "total_input"),
    ],
)
def test_each_limit_can_be_violated(counts, message_count, component):
    limits = ContextBudgetLimits(
        max_context_tokens=10,
        reserved_output_tokens=2,
        max_workspace_prompt_tokens=2,
        max_skill_tokens=2,
        max_file_tokens=2,
        max_user_request_tokens=2,
    )

    report = evaluate(FakeTokenCounter(counts, message_count), limits)

    assert [violation.component for violation in report.violations] == [component]


def test_multiple_violations_have_fixed_order():
    limits = ContextBudgetLimits(
        max_context_tokens=5,
        reserved_output_tokens=1,
        max_workspace_prompt_tokens=0,
        max_skill_tokens=0,
        max_file_tokens=0,
        max_user_request_tokens=0,
    )
    counter = FakeTokenCounter(
        {"workspace": 1, "skill": 1, "file-a": 1, "request": 1},
        message_count=5,
    )

    report = evaluate(counter, limits, file_contents=["file-a"])

    assert [item.component for item in report.violations] == [
        "workspace_prompt",
        "skill",
        "files",
        "user_request",
        "total_input",
    ]


def test_equal_to_every_limit_is_allowed():
    limits = ContextBudgetLimits(
        max_context_tokens=7,
        reserved_output_tokens=2,
        max_workspace_prompt_tokens=1,
        max_skill_tokens=1,
        max_file_tokens=2,
        max_user_request_tokens=1,
    )
    counter = FakeTokenCounter(
        {"workspace": 1, "skill": 1, "file-a": 1, "file-b": 1, "request": 1},
        message_count=5,
    )

    assert evaluate(counter, limits).within_budget is True


@pytest.mark.parametrize(
    ("message_count", "remaining", "ratio"),
    [(3, 2, 0.6), (5, 0, 1.0), (6, -1, 1.2)],
)
def test_remaining_tokens_and_utilization_ratio(message_count, remaining, ratio):
    limits = ContextBudgetLimits(max_context_tokens=7, reserved_output_tokens=2)

    report = evaluate(FakeTokenCounter(message_count=message_count), limits)

    assert report.remaining_input_tokens == remaining
    assert report.utilization_ratio == pytest.approx(ratio)


def test_empty_files_and_empty_text_are_allowed():
    counter = FakeTokenCounter(message_count=0)

    report = evaluate(
        counter,
        workspace_prompt="",
        skill_instruction="",
        file_contents=[],
        user_request="",
        messages=[],
    )

    assert report.file_tokens == 0
    assert report.total_input_tokens == 0
    assert counter.text_calls == ["", "", ""]


@pytest.mark.parametrize("file_contents", [None, "file", b"file", {"file"}])
def test_invalid_file_contents_sequence_is_rejected(file_contents):
    with pytest.raises(ContextBudgetError, match="file_contents"):
        evaluate(FakeTokenCounter(), file_contents=file_contents)


def test_non_string_file_content_is_rejected_without_leaking_content():
    secret = object()

    with pytest.raises(ContextBudgetError) as error_info:
        evaluate(FakeTokenCounter(), file_contents=[secret])

    assert repr(secret) not in str(error_info.value)


@pytest.mark.parametrize(
    "changes",
    [
        {"workspace_prompt": None},
        {"skill_instruction": 1},
        {"user_request": b"request"},
    ],
)
def test_non_string_text_components_are_rejected(changes):
    with pytest.raises(ContextBudgetError, match="must be a string"):
        evaluate(FakeTokenCounter(), **changes)


def test_inputs_are_not_modified_and_report_retains_no_raw_context():
    files = ["file-a", "file-b"]
    messages = [{"role": "user", "content": "request"}]
    original_files = files.copy()
    original_messages = [message.copy() for message in messages]

    report = evaluate(
        FakeTokenCounter(message_count=1),
        file_contents=files,
        messages=messages,
    )

    assert files == original_files
    assert messages == original_messages
    report_fields = {field.name for field in fields(report)}
    assert not report_fields & {
        "workspace_prompt",
        "skill_instruction",
        "file_contents",
        "user_request",
        "messages",
    }
