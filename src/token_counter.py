"""Provider-independent, deterministic token count estimates."""

from collections.abc import Mapping, Sequence
from math import ceil
from typing import Protocol


MESSAGE_OVERHEAD_TOKENS = 4
REPLY_PRIMER_TOKENS = 2
OTHER_CHARACTERS_PER_TOKEN = 4


class TokenCountError(ValueError):
    """Raised when token counter input is invalid."""


class TokenCounter(Protocol):
    """Interface for dependency-injected text and message token counters."""

    def count_text(self, text: str) -> int:
        """Return a token count for text."""
        ...

    def count_messages(
        self,
        messages: Sequence[Mapping[str, str]],
    ) -> int:
        """Return a token count for chat-style messages."""
        ...


class HeuristicTokenCounter:
    """Estimate tokens without a model-specific tokenizer.

    Each common CJK character counts as one token. All other non-whitespace
    characters, including punctuation and digits, count as one token per four
    characters, rounded up. Chat messages add four tokens per message and a
    two-token reply primer. An empty message sequence counts as zero.
    """

    def count_text(self, text: str) -> int:
        """Return a deterministic mixed-language token estimate."""
        if not isinstance(text, str):
            raise TokenCountError("text must be a string")

        cjk_count = 0
        other_count = 0
        for character in text:
            if character.isspace():
                continue
            if self._is_common_cjk(character):
                cjk_count += 1
            else:
                other_count += 1

        return cjk_count + ceil(other_count / OTHER_CHARACTERS_PER_TOKEN)

    def count_messages(
        self,
        messages: Sequence[Mapping[str, str]],
    ) -> int:
        """Estimate content plus fixed chat-message structure overhead."""
        if isinstance(messages, (str, bytes)) or not isinstance(
            messages,
            Sequence,
        ):
            raise TokenCountError("messages must be a sequence of mappings")
        if not messages:
            return 0

        content_tokens = 0
        for index, message in enumerate(messages):
            if not isinstance(message, Mapping):
                raise TokenCountError(
                    f"message at index {index} must be a mapping"
                )
            if "role" not in message:
                raise TokenCountError(
                    f"message at index {index} must include role"
                )
            if "content" not in message:
                raise TokenCountError(
                    f"message at index {index} must include content"
                )

            role = message["role"]
            content = message["content"]
            if not isinstance(role, str) or not role.strip():
                raise TokenCountError(
                    f"message at index {index} has an invalid role"
                )
            if not isinstance(content, str):
                raise TokenCountError(
                    f"message at index {index} content must be a string"
                )
            content_tokens += self.count_text(content)

        return (
            content_tokens
            + len(messages) * MESSAGE_OVERHEAD_TOKENS
            + REPLY_PRIMER_TOKENS
        )

    @staticmethod
    def _is_common_cjk(character: str) -> bool:
        code_point = ord(character)
        return (
            0x3400 <= code_point <= 0x4DBF
            or 0x4E00 <= code_point <= 0x9FFF
            or 0xF900 <= code_point <= 0xFAFF
        )
