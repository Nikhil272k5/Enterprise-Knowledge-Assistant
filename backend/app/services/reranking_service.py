"""Reranking: Cohere Rerank -> local cross-encoder -> RRF order (with calibrated confidence).

`final_score` is always a 0..1 evidence-confidence value used for the refusal threshold, no matter
which reranker produced the ordering.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from functools import lru_cache

import httpx

from app.core.config import get_settings
from app.core.exceptions import ProviderError
from app.core.logging import log_event
from app.core.resilience import CircuitBreaker, retry_call
from app.core.text_utils import extract_identifiers, term_coverage
from app.services.vector_search_service import Candidate

logger = logging.getLogger(__name__)
_cohere_breaker = CircuitBreaker("cohere-rerank")


@dataclass
class RerankOutcome:
    candidates: list[Candidate]
    reranker: str  # cohere | cross-encoder | none
    used: bool
    fallback_reason: str | None = None


def heuristic_confidence(question: str, c: Candidate, max_rrf: float) -> float:
    """Calibrated 0..1 evidence score from lexical coverage, dense similarity and RRF strength."""
    passage = f"{c.section_title or ''} {c.text}"
    coverage = term_coverage(question, passage)
    vec = min(1.0, max(0.0, (c.vector_score or 0.0) / 0.6))
    rrf = (c.rrf_score / max_rrf) if max_rrf else 0.0
    score = 0.65 * coverage + 0.25 * vec + 0.10 * rrf
    ids = [i.lower() for i in extract_identifiers(question)]
    if ids and any(i in c.text.lower() for i in ids):
        score = max(score, 0.9)  # an exact code/identifier hit is strong evidence
    return round(min(1.0, score), 4)


@lru_cache(maxsize=1)
def _cross_encoder(name: str):  # pragma: no cover - optional heavy dependency
    from sentence_transformers import CrossEncoder

    return CrossEncoder(name)


def _cross_encoder_available() -> bool:
    try:
        import sentence_transformers  # noqa: F401
    except ImportError:
        return False
    return True


class RerankingService:
    def rerank(self, question: str, candidates: list[Candidate], *, top_n: int) -> RerankOutcome:
        s = get_settings()
        if not candidates:
            return RerankOutcome([], "none", False, "no_candidates")
        max_rrf = max(c.rrf_score for c in candidates)
        pool = list(candidates)

        if s.reranker_enabled:
            if s.cohere_api_key:
                try:
                    scores = retry_call(
                        lambda: _cohere_breaker.call(lambda: self._cohere(question, pool)),
                        retries=s.provider_max_retries,
                        base_delay=s.provider_backoff_base_seconds,
                        op="rerank",
                    )
                    return self._finish(question, pool, scores, "cohere", max_rrf, top_n)
                except ProviderError as exc:
                    log_event(logger, "rerank_failed_fallback", level=logging.WARNING, category=exc.category)
            elif _cross_encoder_available():  # pragma: no cover - optional dependency
                try:
                    model = _cross_encoder(s.cross_encoder_model)
                    raw = model.predict([(question, f"{c.section_title or ''}\n{c.text}") for c in pool])
                    scores = [1.0 / (1.0 + math.exp(-float(x))) for x in raw]
                    return self._finish(question, pool, scores, "cross-encoder", max_rrf, top_n)
                except Exception as exc:  # noqa: BLE001
                    log_event(logger, "rerank_failed_fallback", level=logging.WARNING, category=type(exc).__name__)
            else:
                log_event(
                    logger,
                    "reranker_unavailable",
                    level=logging.INFO,
                    reason="no cohere key and sentence-transformers not installed",
                )
        reason = "disabled" if not s.reranker_enabled else "unavailable_or_failed"
        for c in pool:
            c.final_score = heuristic_confidence(question, c, max_rrf)
        return RerankOutcome(pool[:top_n], "none", False, reason)  # RRF order retained

    def _finish(
        self,
        question: str,
        pool: list[Candidate],
        scores: list[float],
        name: str,
        max_rrf: float,
        top_n: int,
    ) -> RerankOutcome:
        for c, sc in zip(pool, scores, strict=True):
            c.rerank_score = round(float(sc), 4)
            heur = heuristic_confidence(question, c, max_rrf)
            # model relevance dominates; coverage guards against confident-but-off-topic hits
            c.final_score = round(0.7 * c.rerank_score + 0.3 * heur, 4)
        pool.sort(key=lambda c: (-(c.rerank_score or 0.0), -c.rrf_score))
        return RerankOutcome(pool[:top_n], name, True)

    def _cohere(self, question: str, pool: list[Candidate]) -> list[float]:
        s = get_settings()
        try:
            resp = httpx.post(
                "https://api.cohere.com/v2/rerank",
                headers={"Authorization": f"Bearer {s.cohere_api_key}"},
                json={
                    "model": s.cohere_rerank_model,
                    "query": question,
                    "documents": [c.text for c in pool],
                    "top_n": len(pool),
                },
                timeout=s.rerank_timeout_seconds,
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderError("rerank timeout", transient=True, category="timeout") from exc
        if resp.status_code == 429 or resp.status_code >= 500:
            raise ProviderError("rerank unavailable", transient=True, category="provider_5xx")
        if resp.status_code >= 400:
            raise ProviderError("rerank rejected", transient=False, category="provider_4xx")
        scores = [0.0] * len(pool)
        for r in resp.json()["results"]:
            scores[r["index"]] = float(r["relevance_score"])
        return scores
