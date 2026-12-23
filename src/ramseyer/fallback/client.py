"""Model clients: the Anthropic API, and a fake for tests and the offline gate.

A client takes a prompt and returns (Answers | None, Usage, error). It never sees the index or the engine; every
answer is checked in code afterwards (verify.py).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable, Protocol

from ramseyer.fallback.schema import Answers


@dataclass
class Usage:
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.calls += other.calls

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class Proposer(Protocol):
    def propose(self, system: str, prompt: str, model: str, effort: str) -> tuple[Answers | None, Usage, str | None]:
        ...


class AnthropicProposer:
    """Claude through the official SDK, with structured output (docs/10-model-fallback.md).

    Credentials come from the environment (ANTHROPIC_API_KEY, or an `ant auth login` profile); ramseyer never stores
    them. Server-side refusal fallback is on: a declined request is re-run on a fallback model in the same call."""

    def __init__(self, timeout: float = 300.0, api_key: str | None = None):
        import anthropic
        self._anthropic = anthropic
        self.client = anthropic.Anthropic(timeout=timeout, **({"api_key": api_key} if api_key else {}))

    def propose(self, system: str, prompt: str, model: str, effort: str) -> tuple[Answers | None, Usage, str | None]:
        a = self._anthropic
        try:
            r = self.client.beta.messages.parse(
                model=model, max_tokens=16000, system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": effort}, output_format=Answers,
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        except a.BadRequestError as e:
            return None, Usage(model=model), f"request rejected: {e.message}"
        except a.RateLimitError:
            return None, Usage(model=model), "rate limited after retries"
        except a.APIStatusError as e:
            return None, Usage(model=model), f"API error {e.status_code}"
        except a.APIConnectionError:
            return None, Usage(model=model), "could not reach the API"
        except ValueError as e:                     # pydantic / JSON: output cut off or not in the schema
            return None, Usage(model=model, calls=1), f"answer not in the schema: {str(e)[:120]}"
        u = Usage(model=r.model or model, input_tokens=r.usage.input_tokens or 0,
                  output_tokens=r.usage.output_tokens or 0, calls=1)
        if r.stop_reason != "end_turn":
            why = {"refusal": "the model declined", "max_tokens": "answer cut off",
                   "schema_enforcement_failed": "answer did not match the schema"}.get(r.stop_reason, r.stop_reason)
            return None, u, why
        if r.parsed_output is None:
            return None, u, "empty answer"
        return r.parsed_output, u, None


@dataclass
class FakeProposer:
    """Answers from a function of (prompt, model); counts calls. For unit tests and the offline gate."""
    answer: Callable[[str, str], dict | None]
    tokens_per_call: tuple[int, int] = (1000, 200)
    calls: list[tuple[str, str]] = field(default_factory=list)

    def propose(self, system: str, prompt: str, model: str, effort: str) -> tuple[Answers | None, Usage, str | None]:
        self.calls.append((model, prompt))
        u = Usage(model=model, input_tokens=self.tokens_per_call[0], output_tokens=self.tokens_per_call[1], calls=1)
        out = self.answer(prompt, model)
        if out is None:
            return None, u, "the model declined"
        try:
            return Answers.model_validate_json(json.dumps(out)), u, None
        except ValueError as e:
            return None, u, f"answer not in the schema: {str(e)[:120]}"
