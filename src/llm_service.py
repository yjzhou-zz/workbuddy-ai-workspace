"""Provider-agnostic OpenAI-compatible text generation service."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from openai import OpenAI

from src.llm_config import LLMConfig


_ALLOWED_ROLES = frozenset({"system", "user", "assistant"})


class LLMInputError(ValueError):
    """Raised when LLM messages are missing or invalid."""


class LLMRequestError(RuntimeError):
    """Raised when the OpenAI-compatible request fails."""


class LLMResponseError(RuntimeError):
    """Raised when the LLM returns an unusable response."""


class LLMService:
    """Generate text through an OpenAI-compatible chat API."""

    def __init__(
        self,
        config: LLMConfig,
        client_factory: Callable[..., Any] = OpenAI,
    ) -> None:
        self._config = config

        try:
            self._client = client_factory(
                base_url=config.base_url,
                api_key=config.api_key,
                timeout=config.timeout,
            )
        except Exception as error:
            raise LLMRequestError(
                "Failed to initialize the LLM client"
            ) from error

    def generate_text(
        self,
        messages: Sequence[Mapping[str, str]],
    ) -> str:
        """Generate and return a validated plain-text response."""
        normalized_messages = self._validate_messages(messages)

        try:
            response = self._client.chat.completions.create(
                model=self._config.model,
                messages=normalized_messages,
            )
        except Exception as error:
            raise LLMRequestError("LLM request failed") from error

        choices = getattr(response, "choices", None)
        if not choices:
            raise LLMResponseError(
                "LLM response contained no choices"
            )

        first_choice = choices[0]
        message = getattr(first_choice, "message", None)
        if message is None:
            raise LLMResponseError(
                "LLM response contained no message"
            )

        content = getattr(message, "content", None)
        if not isinstance(content, str) or not content.strip():
            raise LLMResponseError(
                "LLM response contained no text"
            )

        return content.strip()

    @staticmethod
    def _validate_messages(
        messages: Sequence[Mapping[str, str]],
    ) -> list[dict[str, str]]:
        """Validate text chat messages before sending a request."""
        if isinstance(messages, (str, bytes)) or not isinstance(
            messages,
            Sequence,
        ):
            raise LLMInputError(
                "messages must be a non-empty sequence"
            )

        if not messages:
            raise LLMInputError(
                "messages must not be empty"
            )

        normalized_messages: list[dict[str, str]] = []

        for index, message in enumerate(messages):
            if not isinstance(message, Mapping):
                raise LLMInputError(
                    f"message at index {index} must be a mapping"
                )

            role = message.get("role")
            content = message.get("content")

            if role not in _ALLOWED_ROLES:
                raise LLMInputError(
                    f"message at index {index} has an invalid role"
                )

            if not isinstance(content, str) or not content.strip():
                raise LLMInputError(
                    f"message at index {index} has empty content"
                )

            normalized_messages.append(
                {
                    "role": role,
                    "content": content,
                }
            )

        return normalized_messages