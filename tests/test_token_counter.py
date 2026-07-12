import pytest

from src.token_counter import (
    MESSAGE_OVERHEAD_TOKENS,
    REPLY_PRIMER_TOKENS,
    HeuristicTokenCounter,
    TokenCountError,
    TokenCounter,
)


@pytest.fixture
def counter():
    return HeuristicTokenCounter()


def test_counter_implements_protocol_shape(counter):
    assert isinstance(counter.count_text("text"), int)
    assert callable(counter.count_messages)
    assert TokenCounter is not None


@pytest.mark.parametrize("text", ["", "   \n\t"])
def test_empty_or_whitespace_text_returns_zero(counter, text):
    assert counter.count_text(text) == 0


def test_english_text_has_fixed_estimate(counter):
    assert counter.count_text("Hello world") == 3


def test_chinese_text_counts_each_character(counter):
    assert counter.count_text("团队空间") == 4


def test_mixed_language_text_has_fixed_estimate(counter):
    assert counter.count_text("团队 AI 2026!") == 4


def test_digits_and_punctuation_are_counted(counter):
    assert counter.count_text("1234!?") == 2


def test_estimate_is_monotonic_for_appended_text(counter):
    assert counter.count_text("abcdabcdefgh") >= counter.count_text("abcd")


def test_estimate_is_deterministic(counter):
    assert counter.count_text("Same 文本 123!") == 4
    assert counter.count_text("Same 文本 123!") == 4


@pytest.mark.parametrize("text", [None, 123, b"text", ["text"]])
def test_non_string_text_is_rejected(counter, text):
    with pytest.raises(TokenCountError, match="text must be a string"):
        counter.count_text(text)


def test_empty_messages_return_zero(counter):
    assert counter.count_messages([]) == 0


def test_single_message_includes_structure_and_reply_overhead(counter):
    messages = [{"role": "custom", "content": "abcd"}]

    assert counter.count_messages(messages) == 7
    assert 7 == 1 + MESSAGE_OVERHEAD_TOKENS + REPLY_PRIMER_TOKENS


def test_multiple_messages_accumulate_content_and_overhead(counter):
    messages = [
        {"role": "system", "content": "团队"},
        {"role": "user", "content": "abcdefgh"},
    ]

    assert counter.count_messages(messages) == 14


@pytest.mark.parametrize("messages", ["messages", b"messages", None, {"x": 1}])
def test_invalid_message_sequence_is_rejected(counter, messages):
    with pytest.raises(TokenCountError, match="must be a sequence"):
        counter.count_messages(messages)


def test_non_mapping_message_is_rejected(counter):
    with pytest.raises(TokenCountError, match="must be a mapping"):
        counter.count_messages(["message"])


def test_missing_role_is_rejected(counter):
    with pytest.raises(TokenCountError, match="include role"):
        counter.count_messages([{"content": "text"}])


@pytest.mark.parametrize("role", ["", "   ", None, 1])
def test_empty_or_non_string_role_is_rejected(counter, role):
    with pytest.raises(TokenCountError, match="invalid role"):
        counter.count_messages([{"role": role, "content": "text"}])


def test_missing_content_is_rejected(counter):
    with pytest.raises(TokenCountError, match="include content"):
        counter.count_messages([{"role": "user"}])


@pytest.mark.parametrize("content", [None, 1, b"text"])
def test_non_string_content_is_rejected(counter, content):
    with pytest.raises(TokenCountError, match="content must be a string"):
        counter.count_messages([{"role": "user", "content": content}])


def test_messages_are_not_modified(counter):
    messages = [
        {"role": "system", "content": "Keep this exact."},
        {"role": "extension", "content": "也保持不变"},
    ]
    original = [message.copy() for message in messages]

    assert counter.count_messages(messages) == 19
    assert messages == original
