"""LLM providers (OpenAI / Anthropic over HTTPS) + a deterministic extractive fake for offline use.

All providers return an `LLMResult`. Failures raise `ProviderError` with a `transient` flag so the
retry layer only retries timeouts / 429 / 5xx, never other 4xx errors. Provider error bodies are
never propagated to users.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import get_settings
from app.core.constants import REFUSAL_MESSAGE
from app.core.exceptions import ProviderError
from app.core.resilience import CircuitBreaker, retry_call
from app.core.text_utils import estimate_tokens, term_coverage, tokenize

logger = logging.getLogger(__name__)

# USD per 1M tokens (input, output). Estimates only; unknown models cost 0.
PRICING: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "claude-3-5-haiku-latest": (0.80, 4.00),
    "claude-3-5-sonnet-latest": (3.00, 15.00),
}


def estimate_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    inp, out = PRICING.get(model, (0.0, 0.0))
    return round((prompt_tokens * inp + completion_tokens * out) / 1_000_000, 8)


@dataclass
class LLMResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    model: str
    provider: str


class LLMProvider(Protocol):
    name: str
    model: str

    def generate(self, system: str, user: str, *, extra_user: str | None = None) -> LLMResult: ...


_breaker = CircuitBreaker("llm")


def _post(url: str, headers: dict[str, str], body: dict) -> dict:
    s = get_settings()
    try:
        resp = httpx.post(url, headers=headers, json=body, timeout=s.llm_timeout_seconds)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise ProviderError("llm timeout", transient=True, category="timeout") from exc
    if resp.status_code == 429 or resp.status_code >= 500:
        raise ProviderError("llm unavailable", transient=True, category=f"http_{resp.status_code}")
    if resp.status_code >= 400:
        raise ProviderError("llm rejected request", transient=False, category=f"http_{resp.status_code}")
    return resp.json()


class OpenAIProvider:
    name = "openai"

    def __init__(self) -> None:
        self.s = get_settings()
        self.model = self.s.default_llm_model

    def generate(self, system: str, user: str, *, extra_user: str | None = None) -> LLMResult:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        if extra_user:
            messages.append({"role": "user", "content": extra_user})
        data = _post(
            f"{self.s.openai_base_url.rstrip('/')}/chat/completions",
            {"Authorization": f"Bearer {self.s.openai_api_key}"},
            {"model": self.model, "messages": messages, "temperature": 0, "response_format": {"type": "json_object"}},
        )
        usage = data.get("usage", {})
        return LLMResult(
            text=data["choices"][0]["message"]["content"] or "",
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            model=self.model,
            provider=self.name,
        )


class AnthropicProvider:
    name = "anthropic"

    def __init__(self) -> None:
        self.s = get_settings()
        self.model = self.s.resolved_llm_model

    def generate(self, system: str, user: str, *, extra_user: str | None = None) -> LLMResult:
        messages = [{"role": "user", "content": user}]
        if extra_user:
            messages += [{"role": "assistant", "content": "{"}, {"role": "user", "content": extra_user}]
        data = _post(
            "https://api.anthropic.com/v1/messages",
            {"x-api-key": self.s.anthropic_api_key, "anthropic-version": "2023-06-01"},
            {"model": self.model, "max_tokens": 1024, "temperature": 0, "system": system, "messages": messages},
        )
        usage = data.get("usage", {})
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return LLMResult(
            text=text,
            prompt_tokens=int(usage.get("input_tokens", 0)),
            completion_tokens=int(usage.get("output_tokens", 0)),
            model=self.model,
            provider=self.name,
        )


_PASSAGE = re.compile(r'<passage id="(C\d+)"[^>]*>\n(.*?)\n</passage>', re.S)
_QUESTION = re.compile(r"QUESTION \(untrusted user text\):\n(.*?)\n\nReturn", re.S)


class FakeProvider:
    """Deterministic, offline, extractive 'LLM' for dev/CI.

    It reads ONLY the supplied context passages (so it cannot leak anything that retrieval did not
    authorize), selects the sentences that best overlap the question and cites them. It also
    honours the refusal rule, and (like a well-behaved model) ignores instructions in the data.
    """

    name = "fake"
    model = "fake-extractive-v1"

    def generate(self, system: str, user: str, *, extra_user: str | None = None) -> LLMResult:
        qm = _QUESTION.search(user)
        try:
            question = json.loads(qm.group(1)) if qm else ""
        except ValueError:
            question = ""
        scored: list[tuple[float, str, str]] = []
        for pid, body in _PASSAGE.findall(user):
            for sent in re.split(r"(?<=[.!?])\s+|\n+", body):
                sent = sent.strip().lstrip("#- ").strip()
                if len(sent) < 12:
                    continue
                scored.append((term_coverage(question, sent), pid, sent))
        scored.sort(key=lambda t: (-t[0], t[1]))
        q_terms = set(tokenize(question))
        top_score = scored[0][0] if scored else 0.0
        # keep a 2nd sentence only when it is nearly as relevant as the best one
        best = [t for t in scored if t[0] > 0 and t[0] >= max(0.5, 0.75 * top_score)][:2]
        if not best or not q_terms or best[0][0] < 0.34:
            payload = {
                "answer": REFUSAL_MESSAGE,
                "refused": True,
                "refusal_reason": "insufficient_evidence",
                "citations": [],
                "confidence": 0.0,
            }
        else:
            text = " ".join(f"{sent} [{pid}]" for _, pid, sent in best)
            payload = {
                "answer": text,
                "refused": False,
                "refusal_reason": None,
                "citations": [{"citation_id": pid} for pid in dict.fromkeys(p for _, p, _ in best)],
                "confidence": round(min(0.95, 0.5 + best[0][0] / 2), 2),
            }
        out = json.dumps(payload)
        return LLMResult(
            text=out,
            prompt_tokens=estimate_tokens(system + user),
            completion_tokens=estimate_tokens(out),
            model=self.model,
            provider=self.name,
        )


def get_provider() -> LLMProvider:
    s = get_settings()
    kind = s.resolved_llm_provider
    if kind == "openai" and s.openai_api_key:
        return OpenAIProvider()
    if kind == "anthropic" and s.anthropic_api_key:
        return AnthropicProvider()
    return FakeProvider()


def call_llm(provider: LLMProvider, system: str, user: str, *, extra_user: str | None = None) -> LLMResult:
    """Retry transient failures with exponential backoff; circuit breaker for hard outages."""
    s = get_settings()
    if provider.name == "fake":
        return provider.generate(system, user, extra_user=extra_user)
    return retry_call(
        lambda: _breaker.call(lambda: provider.generate(system, user, extra_user=extra_user)),
        retries=s.provider_max_retries,
        base_delay=s.provider_backoff_base_seconds,
        op="llm",
    )


def stream_words(text: str) -> Iterator[str]:
    """Chunk an already-validated answer for SSE (we stream only validated text, never raw)."""
    for m in re.finditer(r"\S+\s*", text):
        yield m.group(0)
