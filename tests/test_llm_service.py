from types import SimpleNamespace

import pytest

from src.llm_config import LLMConfig
from src.llm_service import (
    LLMInputError,
    LLMRequestError,
    LLMResponseError,
    LLMService,
)


class FakeCompletions:
    def __init__(
        self,
        content="Generated text",
        choices=None,
        error=None,
    ):
        self.content = content
        self.choices = choices
        self.error = error
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)

        if self.error is not None:
            raise self.error

        choices = self.choices
        if choices is None:
            choices = [
                SimpleNamespace(
                    message=SimpleNamespace(content=self.content)
                )
            ]

        return SimpleNamespace(choices=choices)


class FakeClient:
    def __init__(self, completions):
        self.chat = SimpleNamespace(completions=completions)


class FakeClientFactory:
    def __init__(self, client=None, error=None):
        self.client = client
        self.error = error
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)

        if self.error is not None:
            raise self.error

        return self.client


@pytest.fixture
def config():
    return LLMConfig(
        base_url="https://example.test/v1",
        api_key="fake-test-key",
        model="runtime-model",
        timeout=17,
    )


def build_service(config, completions):
    return LLMService(
        config,
        client_factory=FakeClientFactory(
            FakeClient(completions)
        ),
    )


def test_service_builds_client_entirely_from_config(config):
    factory = FakeClientFactory(
        FakeClient(FakeCompletions())
    )

    LLMService(config, client_factory=factory)

    assert factory.calls == [
        {
            "base_url": config.base_url,
            "api_key": config.api_key,
            "timeout": config.timeout,
        }
    ]


def test_service_converts_client_initialization_error(config):
    factory = FakeClientFactory(
        error=RuntimeError("client initialization failed")
    )

    with pytest.raises(
        LLMRequestError,
        match="Failed to initialize the LLM client",
    ):
        LLMService(config, client_factory=factory)


def test_generate_text_uses_configured_model_and_messages(config):
    completions = FakeCompletions(content="Fake answer")
    service = build_service(config, completions)

    messages = [
        {"role": "system", "content": "Be concise."},
        {"role": "user", "content": "Hello"},
    ]

    result = service.generate_text(messages)

    assert result == "Fake answer"
    assert completions.calls == [
        {
            "model": "runtime-model",
            "messages": messages,
        }
    ]


def test_generate_text_strips_response(config):
    service = build_service(
        config,
        FakeCompletions(content="  Fake answer \n"),
    )

    result = service.generate_text(
        [{"role": "user", "content": "Hello"}]
    )

    assert result == "Fake answer"


@pytest.mark.parametrize(
    "messages",
    [
        [],
        "",
        b"",
    ],
)
def test_generate_text_rejects_empty_or_invalid_sequence(
    config,
    messages,
):
    service = build_service(config, FakeCompletions())

    with pytest.raises(LLMInputError):
        service.generate_text(messages)


def test_generate_text_rejects_non_mapping_message(config):
    service = build_service(config, FakeCompletions())

    with pytest.raises(
        LLMInputError,
        match="must be a mapping",
    ):
        service.generate_text(["not-a-message"])


@pytest.mark.parametrize(
    "message",
    [
        {"role": "tool", "content": "Hello"},
        {"role": "", "content": "Hello"},
        {"content": "Hello"},
    ],
)
def test_generate_text_rejects_invalid_role(config, message):
    service = build_service(config, FakeCompletions())

    with pytest.raises(
        LLMInputError,
        match="invalid role",
    ):
        service.generate_text([message])


@pytest.mark.parametrize(
    "message",
    [
        {"role": "user", "content": ""},
        {"role": "user", "content": "   "},
        {"role": "user", "content": None},
        {"role": "user"},
    ],
)
def test_generate_text_rejects_empty_content(config, message):
    service = build_service(config, FakeCompletions())

    with pytest.raises(
        LLMInputError,
        match="empty content",
    ):
        service.generate_text([message])


def test_generate_text_converts_request_error(config):
    completions = FakeCompletions(
        error=RuntimeError("provider unavailable")
    )
    service = build_service(config, completions)

    with pytest.raises(
        LLMRequestError,
        match="LLM request failed",
    ):
        service.generate_text(
            [{"role": "user", "content": "Hello"}]
        )


@pytest.mark.parametrize(
    "response",
    [
        SimpleNamespace(),
        SimpleNamespace(choices=None),
        SimpleNamespace(choices=[]),
    ],
)
def test_generate_text_rejects_missing_choices(config, response):
    class CustomCompletions:
        def create(self, **kwargs):
            return response

    service = build_service(config, CustomCompletions())

    with pytest.raises(
        LLMResponseError,
        match="no choices",
    ):
        service.generate_text(
            [{"role": "user", "content": "Hello"}]
        )


def test_generate_text_rejects_missing_message(config):
    completions = FakeCompletions(
        choices=[SimpleNamespace()]
    )
    service = build_service(config, completions)

    with pytest.raises(
        LLMResponseError,
        match="no message",
    ):
        service.generate_text(
            [{"role": "user", "content": "Hello"}]
        )


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "   ",
    ],
)
def test_generate_text_rejects_missing_text(config, content):
    service = build_service(
        config,
        FakeCompletions(content=content),
    )

    with pytest.raises(
        LLMResponseError,
        match="no text",
    ):
        service.generate_text(
            [{"role": "user", "content": "Hello"}]
        )


def test_errors_do_not_expose_api_key(config):
    completions = FakeCompletions(
        error=RuntimeError("provider failed")
    )
    service = build_service(config, completions)

    with pytest.raises(LLMRequestError) as error_info:
        service.generate_text(
            [{"role": "user", "content": "Sensitive request"}]
        )

    assert config.api_key not in str(error_info.value)
    assert "Sensitive request" not in str(error_info.value)