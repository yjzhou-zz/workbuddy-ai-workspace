"""LLM environment configuration."""

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"


class LLMConfigError(ValueError):
    """Raised when required LLM configuration is missing or invalid."""


@dataclass(frozen=True)
class LLMConfig:
    """Validated configuration for an OpenAI-compatible LLM endpoint."""

    base_url: str
    api_key: str
    model: str
    timeout: float

    @classmethod
    def from_env(cls) -> "LLMConfig":
        """Build configuration from the current process environment."""
        base_url = os.getenv("LLM_BASE_URL", "").strip()
        api_key = os.getenv("LLM_API_KEY", "").strip()
        model = os.getenv("LLM_MODEL", "").strip()
        timeout_value = os.getenv("LLM_TIMEOUT_SECONDS", "").strip()

        missing = [
            name
            for name, value in (
                ("LLM_BASE_URL", base_url),
                ("LLM_API_KEY", api_key),
                ("LLM_MODEL", model),
                ("LLM_TIMEOUT_SECONDS", timeout_value),
            )
            if not value
        ]
        if missing:
            raise LLMConfigError(
                f"Missing required LLM configuration: {', '.join(missing)}"
            )

        try:
            timeout = float(timeout_value)
        except ValueError as error:
            raise LLMConfigError(
                "LLM_TIMEOUT_SECONDS must be a positive number"
            ) from error

        if timeout <= 0:
            raise LLMConfigError(
                "LLM_TIMEOUT_SECONDS must be a positive number"
            )

        return cls(
            base_url=base_url,
            api_key=api_key,
            model=model,
            timeout=timeout,
        )


def load_llm_config(
    env_file: Path | str = DEFAULT_ENV_FILE,
) -> LLMConfig:
    """Load a local .env file and return validated LLM configuration."""
    env_path = Path(env_file)

    if not env_path.is_file():
        raise LLMConfigError(
            f"LLM environment file was not found: {env_path}"
        )

    load_dotenv(dotenv_path=env_path, override=False)
    return LLMConfig.from_env()