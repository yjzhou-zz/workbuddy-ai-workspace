import pytest

from src.llm_config import LLMConfig, LLMConfigError


ENV_NAMES = (
    "LLM_BASE_URL",
    "LLM_API_KEY",
    "LLM_MODEL",
    "LLM_TIMEOUT_SECONDS",
)


def test_llm_config_reads_all_values_from_environment(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("LLM_API_KEY", "fake-test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "12.5")

    config = LLMConfig.from_env()

    assert config == LLMConfig(
        base_url="https://example.test/v1",
        api_key="fake-test-key",
        model="test-model",
        timeout=12.5,
    )


@pytest.mark.parametrize("missing_name", ENV_NAMES)
def test_llm_config_rejects_missing_required_value(monkeypatch, missing_name):
    for name in ENV_NAMES:
        monkeypatch.setenv(name, "test-value")
    monkeypatch.delenv(missing_name)

    with pytest.raises(LLMConfigError, match=missing_name):
        LLMConfig.from_env()


@pytest.mark.parametrize("timeout", ["zero", "0", "-1"])
def test_llm_config_rejects_invalid_timeout(monkeypatch, timeout):
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("LLM_API_KEY", "fake-test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", timeout)

    with pytest.raises(LLMConfigError, match="positive number"):
        LLMConfig.from_env()
