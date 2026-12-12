"""LLM usage tracking: calls, tokens, latency and cost.

Attach a UsageTracker to a graph or chain invocation with
config={"callbacks": [tracker]}. LangChain passes the
callbacks down to every model call made inside the run, so
the agents need no changes.
"""

import threading
from dataclasses import dataclass, field
from time import perf_counter

from langchain_core.callbacks import BaseCallbackHandler

from config.settings import settings


@dataclass
class LLMCall:

    model: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    error: bool = False


# eq=False keeps identity hashing: LangChain puts handlers in sets.
@dataclass(eq=False)
class UsageTracker(BaseCallbackHandler):

    calls: list = field(default_factory=list)
    _started: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # callbacks may arrive from several threads
    run_inline = False

    def __post_init__(self):
        super().__init__()

    def _start(self, run_id, metadata):

        model = (metadata or {}).get("ls_model_name") or "unknown"

        with self._lock:
            self._started[run_id] = (perf_counter(), model)

    def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kwargs):
        self._start(run_id, metadata)

    def on_llm_start(self, serialized, prompts, *, run_id, metadata=None, **kwargs):
        self._start(run_id, metadata)

    def _finish(self, run_id, input_tokens=0, output_tokens=0, error=False):

        with self._lock:
            started, model = self._started.pop(run_id, (perf_counter(), "unknown"))
            self.calls.append(LLMCall(
                model=model,
                latency_ms=(perf_counter() - started) * 1000,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                error=error,
            ))

    def on_llm_end(self, response, *, run_id, **kwargs):

        input_tokens = output_tokens = 0

        for generations in response.generations:
            for generation in generations:
                usage = getattr(
                    getattr(generation, "message", None), "usage_metadata", None
                ) or {}
                input_tokens += int(usage.get("input_tokens", 0) or 0)
                output_tokens += int(usage.get("output_tokens", 0) or 0)

        self._finish(run_id, input_tokens, output_tokens)

    def on_llm_error(self, error, *, run_id, **kwargs):
        self._finish(run_id, error=True)

    # ------------------------------------------------------------

    def summary(self) -> dict:

        with self._lock:
            calls = list(self.calls)

        input_tokens = sum(c.input_tokens for c in calls)
        output_tokens = sum(c.output_tokens for c in calls)

        return {
            "llm_calls": len(calls),
            "llm_errors": sum(c.error for c in calls),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "llm_latency_ms": round(sum(c.latency_ms for c in calls), 1),
            "cost_usd": round(estimate_cost(input_tokens, output_tokens), 6),
        }


def estimate_cost(input_tokens: int, output_tokens: int) -> float:
    """Configured price per 1,000 tokens (0 for the local model)."""

    return (
        input_tokens / 1000 * settings.LLM_COST_PER_1K_INPUT_TOKENS
        + output_tokens / 1000 * settings.LLM_COST_PER_1K_OUTPUT_TOKENS
    )


def percentile(values, q: float):

    if not values:
        return None

    ordered = sorted(values)
    index = (len(ordered) - 1) * q
    low = int(index)
    high = min(low + 1, len(ordered) - 1)

    return ordered[low] + (ordered[high] - ordered[low]) * (index - low)
