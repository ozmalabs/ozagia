"""Cost estimates and observations for delivering a work package's context."""
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class TranslationCost:
    """Producer work shared by one or more handovers; count each reference once."""

    estimated_input_tokens: int | None = None
    estimated_output_tokens: int | None = None
    estimated_seconds: float | None = None
    observed_uncached_input_tokens: int | None = None
    observed_output_tokens: int | None = None
    observed_seconds: float | None = None


@dataclass(frozen=True)
class ContextCost:
    """One delivery option. Unknown measurements stay None, not zero.

    Prompt occupancy includes cached tokens. Prefill represents uncached input
    and can be expressed as a range for warm versus cold execution. Translation
    is a producer-side turn, distinct from worker-side rediscovery and rework.
    """

    delivery: Literal['fork', 'handoff', 'continue']
    initial_prompt_tokens: int | None = None
    execution_growth_tokens: int | None = None
    estimated_uncached_initial_tokens: tuple[int, int] | None = None
    observed_uncached_initial_tokens: int | None = None
    translation_ref: str | None = None
    repeated_lookups: int | None = None
    verification_errors: tuple[str, ...] | None = None

    def headroom(self, context_limit: int, output_reserve: int) -> int | None:
        if self.initial_prompt_tokens is None or self.execution_growth_tokens is None:
            return None
        return context_limit - output_reserve - self.initial_prompt_tokens - self.execution_growth_tokens
