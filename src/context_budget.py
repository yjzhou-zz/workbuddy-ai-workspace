"""Provider-independent context token budget evaluation."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from src.token_counter import TokenCounter


VIOLATION_COMPONENTS = (
    "workspace_prompt",
    "skill",
    "files",
    "user_request",
    "total_input",
)


class ContextBudgetError(ValueError):
    """Raised when context budget configuration or input is invalid."""


def _validate_integer(value: int, field_name: str, minimum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ContextBudgetError(
            f"{field_name} must be an integer greater than or equal to {minimum}"
        )


@dataclass(frozen=True)
class ContextBudgetLimits:
    """Immutable limits for context input components and reserved output."""

    max_context_tokens: int = 18000
    reserved_output_tokens: int = 2048
    max_workspace_prompt_tokens: int = 2000
    max_skill_tokens: int = 3000
    max_file_tokens: int = 9000
    max_user_request_tokens: int = 1500

    def __post_init__(self) -> None:
        _validate_integer(self.max_context_tokens, "max_context_tokens", 1)
        _validate_integer(
            self.reserved_output_tokens,
            "reserved_output_tokens",
            0,
        )
        if self.reserved_output_tokens >= self.max_context_tokens:
            raise ContextBudgetError(
                "reserved_output_tokens must be less than max_context_tokens"
            )
        for field_name in (
            "max_workspace_prompt_tokens",
            "max_skill_tokens",
            "max_file_tokens",
            "max_user_request_tokens",
        ):
            _validate_integer(getattr(self, field_name), field_name, 0)

    @property
    def max_input_tokens(self) -> int:
        """Return context capacity after reserving output tokens."""
        return self.max_context_tokens - self.reserved_output_tokens


@dataclass(frozen=True)
class BudgetViolation:
    """Describe one component whose token use exceeds its limit."""

    component: str
    used_tokens: int
    limit_tokens: int

    def __post_init__(self) -> None:
        if self.component not in VIOLATION_COMPONENTS:
            raise ContextBudgetError("component is not a supported budget component")
        _validate_integer(self.used_tokens, "used_tokens", 0)
        _validate_integer(self.limit_tokens, "limit_tokens", 0)


@dataclass(frozen=True)
class ContextBudgetReport:
    """Immutable numeric context budget evaluation result."""

    workspace_prompt_tokens: int
    skill_tokens: int
    file_tokens: int
    user_request_tokens: int
    total_input_tokens: int
    max_input_tokens: int
    reserved_output_tokens: int
    max_context_tokens: int
    remaining_input_tokens: int
    violations: tuple[BudgetViolation, ...]

    @property
    def within_budget(self) -> bool:
        """Return whether no component or total limit was exceeded."""
        return not self.violations

    @property
    def utilization_ratio(self) -> float:
        """Return total input use divided by available input capacity."""
        return self.total_input_tokens / self.max_input_tokens


class ContextBudget:
    """Evaluate component and total usage through an injected TokenCounter."""

    def __init__(
        self,
        limits: ContextBudgetLimits,
        token_counter: TokenCounter,
    ) -> None:
        if not isinstance(limits, ContextBudgetLimits):
            raise ContextBudgetError("limits must be ContextBudgetLimits")
        if not callable(getattr(token_counter, "count_text", None)) or not callable(
            getattr(token_counter, "count_messages", None)
        ):
            raise ContextBudgetError("token_counter must implement TokenCounter")
        self.limits = limits
        self.token_counter = token_counter

    def evaluate(
        self,
        *,
        workspace_prompt: str,
        skill_instruction: str,
        file_contents: Sequence[str],
        user_request: str,
        messages: Sequence[Mapping[str, str]],
    ) -> ContextBudgetReport:
        """Return a numeric report without retaining or modifying context."""
        self._validate_text(workspace_prompt, "workspace_prompt")
        self._validate_text(skill_instruction, "skill_instruction")
        self._validate_text(user_request, "user_request")
        if isinstance(file_contents, (str, bytes)) or not isinstance(
            file_contents,
            Sequence,
        ):
            raise ContextBudgetError(
                "file_contents must be a non-string sequence"
            )
        for index, content in enumerate(file_contents):
            if not isinstance(content, str):
                raise ContextBudgetError(
                    f"file content at index {index} must be a string"
                )

        workspace_prompt_tokens = self.token_counter.count_text(
            workspace_prompt
        )
        skill_tokens = self.token_counter.count_text(skill_instruction)
        file_tokens = sum(
            self.token_counter.count_text(content) for content in file_contents
        )
        user_request_tokens = self.token_counter.count_text(user_request)
        total_input_tokens = self.token_counter.count_messages(messages)

        usage_and_limits = (
            (
                "workspace_prompt",
                workspace_prompt_tokens,
                self.limits.max_workspace_prompt_tokens,
            ),
            ("skill", skill_tokens, self.limits.max_skill_tokens),
            ("files", file_tokens, self.limits.max_file_tokens),
            (
                "user_request",
                user_request_tokens,
                self.limits.max_user_request_tokens,
            ),
            ("total_input", total_input_tokens, self.limits.max_input_tokens),
        )
        violations = tuple(
            BudgetViolation(component, used_tokens, limit_tokens)
            for component, used_tokens, limit_tokens in usage_and_limits
            if used_tokens > limit_tokens
        )

        return ContextBudgetReport(
            workspace_prompt_tokens=workspace_prompt_tokens,
            skill_tokens=skill_tokens,
            file_tokens=file_tokens,
            user_request_tokens=user_request_tokens,
            total_input_tokens=total_input_tokens,
            max_input_tokens=self.limits.max_input_tokens,
            reserved_output_tokens=self.limits.reserved_output_tokens,
            max_context_tokens=self.limits.max_context_tokens,
            remaining_input_tokens=(
                self.limits.max_input_tokens - total_input_tokens
            ),
            violations=violations,
        )

    @staticmethod
    def _validate_text(value: str, field_name: str) -> None:
        if not isinstance(value, str):
            raise ContextBudgetError(f"{field_name} must be a string")
