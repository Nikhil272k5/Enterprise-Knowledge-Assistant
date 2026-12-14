"""End-to-end question answering: normalize -> cache -> retrieve -> rerank -> threshold -> LLM.

Security invariants (each is covered by tests in tests/security):
  * Retrieval runs only through the SQL authorization filter; the LLM never sees other chunks.
  * Citations are rebuilt from the authorized context - model-supplied ids are only a selector.
  * Cache keys include org, user, permission hash, prompt/retrieval version and ACL epoch.
  * Errors, logs and audit rows carry ids/hashes, never restricted text or provider error bodies.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.authz import Principal, authorization_reason
from app.core.config import get_settings
from app.core.constants import (
    DECISION_ALLOWED,
    DECISION_ERROR,
    DECISION_REFUSED,
    REFUSAL_MESSAGE,
    SAFE_ERROR_MESSAGE,
)
from app.core.exceptions import ProviderError
from app.core.input_safety import normalize_question
from app.core.logging import log_event, request_id_ctx, short_hash
from app.prompts.answer_prompt import PROMPT_VERSION, REPAIR_PROMPT, SYSTEM_PROMPT, build_user_prompt
from app.prompts.query_rewrite_prompt import needs_rewrite, rewrite_question
from app.schemas.rag import (
    AnswerResponse,
    LLMAnswer,
    Performance,
    RetrievalSummary,
    RetrievedChunk,
)
from app.services import audit_service, citation_service
from app.services.cache_service import CacheService
from app.services.embedding_service import EmbeddingService
from app.services.hybrid_retrieval_service import (
    assemble_context,
    rrf_fuse,
    top_candidates_for_rerank,
)
from app.services.keyword_search_service import keyword_search
from app.services.llm_service import (
    LLMProvider,
    LLMResult,
    call_llm,
    estimate_cost_usd,
    get_provider,
    stream_words,
)
from app.services.reranking_service import RerankingService
from app.services.tracing_service import QueryTrace, emit
from app.services.vector_search_service import Candidate, vector_search

logger = logging.getLogger(__name__)


@dataclass
class RetrievalOutcome:
    chunks: list[Candidate]
    candidate_count: int
    authorized_candidate_count: int
    vector_used: bool
    keyword_used: bool
    reranker: str
    reranker_used: bool
    retrieval_ms: float
    rerank_ms: float
    all_ranked: list[Candidate] = field(default_factory=list)


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


# --------------------------------------------------------------------------- pure helpers
def evidence_sufficient(chunks: list[Candidate], threshold: float) -> bool:
    """Refusal threshold: the best chunk must meet the configured minimum confidence."""
    return bool(chunks) and max(c.final_score for c in chunks) >= threshold


def parse_llm_json(raw: str) -> LLMAnswer:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{") :] if "{" in text else text
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no json object")
    return LLMAnswer.model_validate(json.loads(text[start : end + 1]))


def to_retrieved(p: Principal, question: str, chunks: list[Candidate]) -> list[RetrievedChunk]:
    out = []
    for c in chunks:
        c.authorization_reason = authorization_reason(p, c.visibility)
        out.append(
            RetrievedChunk(
                chunk_id=uuid.UUID(c.chunk_id),
                document_id=uuid.UUID(c.document_id),
                document_title=c.document_title,
                page_number=c.page_number,
                section_title=c.section_title,
                vector_score=c.vector_score,
                keyword_score=c.keyword_score,
                rrf_score=round(c.rrf_score, 6),
                rerank_score=c.rerank_score,
                final_score=c.final_score,
                excerpt=citation_service.best_quote(question, c.text),
                authorization_reason=c.authorization_reason,
            )
        )
    return out


class RAGService:
    def __init__(
        self,
        db: Session,
        *,
        embedder: EmbeddingService | None = None,
        reranker: RerankingService | None = None,
        provider: LLMProvider | None = None,
        cache: CacheService | None = None,
    ) -> None:
        self.db = db
        self.s = get_settings()
        self.embedder = embedder or EmbeddingService()
        self.reranker = reranker or RerankingService()
        self.provider = provider or get_provider()
        self.cache = cache or CacheService()

    # ------------------------------------------------------------------ retrieval
    def retrieve(self, p: Principal, question: str) -> RetrievalOutcome:
        s = self.s
        t0 = time.perf_counter()
        qvec = self.embedder.embed_query(question)
        vec = vector_search(self.db, p, qvec, top_k=s.vector_top_k)
        kw = keyword_search(self.db, p, question, top_k=s.keyword_top_k)
        fused = rrf_fuse(vec, kw, k=s.rrf_k)
        retrieval_ms = _ms(t0)

        t1 = time.perf_counter()
        outcome = self.reranker.rerank(question, top_candidates_for_rerank(fused), top_n=s.rerank_top_n)
        rerank_ms = _ms(t1)
        ranked = sorted(outcome.candidates, key=lambda c: -c.final_score) if not outcome.used else outcome.candidates
        chunks = assemble_context(
            ranked,
            max_chunks=s.final_top_k,
            token_limit=s.context_token_limit,
            max_per_doc=s.max_chunks_per_document,
        )
        return RetrievalOutcome(
            chunks=chunks,
            candidate_count=len(fused),
            authorized_candidate_count=len(fused),
            vector_used=True,
            keyword_used=True,
            reranker=outcome.reranker,
            reranker_used=outcome.used,
            retrieval_ms=retrieval_ms,
            rerank_ms=rerank_ms,
            all_ranked=ranked,
        )

    # ------------------------------------------------------------------ answering
    def answer(
        self,
        p: Principal,
        raw_question: str,
        *,
        session_id: uuid.UUID | None = None,
        history_user_turns: list[str] | None = None,
        use_cache: bool = True,
    ) -> AnswerResponse:
        return self._answer(p, raw_question, session_id, history_user_turns or [], use_cache, None)

    def answer_events(
        self,
        p: Principal,
        raw_question: str,
        *,
        session_id: uuid.UUID | None = None,
        history_user_turns: list[str] | None = None,
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """Yields SSE (event, data). Only validated, authorized content is ever emitted."""
        events: list[tuple[str, dict[str, Any]]] = []
        yield "retrieval_started", {"message": "Searching authorized documents"}
        resp = self._answer(
            p,
            raw_question,
            session_id,
            history_user_turns or [],
            True,
            lambda name, data: events.append((name, data)),
        )
        yield from events
        if resp.degraded and resp.refusal_reason == "llm_unavailable":
            yield "error", {"message": SAFE_ERROR_MESSAGE}
        for word in stream_words(resp.answer):
            yield "token", {"text": word}
        yield "completed", resp.model_dump(mode="json")

    def _answer(
        self,
        p: Principal,
        raw_question: str,
        session_id: uuid.UUID | None,
        history: list[str],
        use_cache: bool,
        hook: Any,
    ) -> AnswerResponse:
        s = self.s
        t_start = time.perf_counter()
        norm = normalize_question(raw_question)
        question = norm.text
        search_q = rewrite_question(question, history) if needs_rewrite(question, bool(history)) else question
        trace = QueryTrace(
            request_id=request_id_ctx.get(),
            organization_id=p.organization_id,
            user_id=p.user_id,
            session_id=session_id,
            query_hash=hashlib.sha256(question.lower().encode()).hexdigest(),
            groups_hash=p.groups_hash,
            model=self.provider.model,
            provider=self.provider.name,
            prompt_version=PROMPT_VERSION,
            retrieval_config_version=s.retrieval_config_version,
            injection_suspected=norm.injection_suspected,
        )
        groups_used = sorted(str(g) for g in p.group_ids)

        # ---- permission-aware cache -------------------------------------------------
        key = self.cache.key_for(p, search_q)
        if use_cache:
            hit = self.cache.get(key)
            if hit is not None:
                try:
                    resp = AnswerResponse.model_validate(hit)
                    resp.retrieval_summary.cache_hit = True
                    resp.performance = Performance(total_latency_ms=_ms(t_start))
                    resp.request_id, resp.session_id = request_id_ctx.get(), session_id
                    trace.cache_hit, trace.refused = True, resp.refused
                    trace.total_latency_ms = resp.performance.total_latency_ms
                    trace.selected_chunk_ids = [str(c.chunk_id) for c in resp.citations]
                    self._finish(p, trace, question, resp, groups_used, "cache_hit")
                    if hook:
                        hook("sources_ready", {"sources": [c.model_dump(mode="json") for c in resp.citations]})
                    return resp
                except ValidationError:
                    self.cache.invalidate(key)

        # ---- retrieval (authorization enforced in SQL) -------------------------------------
        try:
            r = self.retrieve(p, search_q)
        except ProviderError as exc:
            return self._failure(p, trace, question, groups_used, exc.category, t_start)
        except Exception as exc:  # noqa: BLE001 - never leak internals
            log_event(logger, "retrieval_error", level=logging.ERROR, error_type=type(exc).__name__)
            return self._failure(p, trace, question, groups_used, "retrieval_error", t_start)

        trace.candidate_count, trace.authorized_candidate_count = r.candidate_count, r.authorized_candidate_count
        trace.retrieval_latency_ms, trace.rerank_latency_ms = r.retrieval_ms, r.rerank_ms
        trace.reranker = r.reranker
        trace.retrieved_chunk_ids = [c.chunk_id for c in r.all_ranked]
        trace.retrieved_document_ids = sorted({c.document_id for c in r.all_ranked})
        trace.selected_chunk_ids = [c.chunk_id for c in r.chunks]
        summary = RetrievalSummary(
            candidate_count=r.candidate_count,
            authorized_candidate_count=r.authorized_candidate_count,
            returned_chunk_count=len(r.chunks),
            vector_search_used=r.vector_used,
            keyword_search_used=r.keyword_used,
            reranker_used=r.reranker_used,
            reranker=r.reranker,
            cache_hit=False,
        )
        retrieved = to_retrieved(p, question, r.chunks)
        citations = citation_service.build_citations(question, r.chunks)

        # ---- evidence threshold: no LLM call without evidence ---------------------------------
        if not evidence_sufficient(r.chunks, s.retrieval_score_threshold):
            resp = AnswerResponse(
                answer=REFUSAL_MESSAGE,
                refused=True,
                refusal_reason="insufficient_evidence",
                citations=[],
                retrieved=[],
                confidence=0.0,
                retrieval_summary=summary,
            )
            trace.refused, trace.refusal_reason = True, "insufficient_evidence"
            return self._complete(p, trace, question, resp, groups_used, t_start, cache_key=key, hook=hook)

        # ---- generation + strict validation -------------------------------------------------------
        user_prompt = build_user_prompt(question, r.chunks)
        t_llm = time.perf_counter()
        try:
            llm, parsed = self._generate(user_prompt)
        except ProviderError as exc:
            trace.llm_latency_ms = _ms(t_llm)
            # Provider down but evidence is strong: return the sources with a safe message.
            resp = AnswerResponse(
                answer="The answer service is temporarily unavailable. The most relevant "
                "authorized sources are listed below.",
                refused=False,
                refusal_reason="llm_unavailable",
                citations=citations,
                retrieved=retrieved,
                confidence=0.0,
                retrieval_summary=summary,
                degraded=True,
            )
            trace.error_category, trace.degraded = exc.category, True
            return self._complete(p, trace, question, resp, groups_used, t_start, cache_key=None, hook=hook)
        except (ValueError, ValidationError):
            trace.llm_latency_ms = _ms(t_llm)
            return self._failure(p, trace, question, groups_used, "invalid_llm_output", t_start)

        trace.llm_latency_ms = _ms(t_llm)
        trace.prompt_tokens, trace.completion_tokens = llm.prompt_tokens, llm.completion_tokens
        trace.model, trace.provider = llm.model, llm.provider
        trace.estimated_cost_usd = estimate_cost_usd(llm.model, llm.prompt_tokens, llm.completion_tokens)

        cited_ids = [c.citation_id for c in parsed.citations] + citation_service.ids_in_text(parsed.answer)
        final_cites = citation_service.select_cited(citations, cited_ids)
        refused = parsed.refused
        if not refused and not final_cites:
            # An un-cited factual answer is not grounded: treat as a refusal rather than trust it.
            refused = True
            parsed.refusal_reason = "uncited_answer"
        if refused:
            resp = AnswerResponse(
                answer=REFUSAL_MESSAGE,
                refused=True,
                refusal_reason=parsed.refusal_reason or "insufficient_evidence",
                citations=[],
                retrieved=[],
                confidence=0.0,
                retrieval_summary=summary,
                model=llm.model,
            )
            trace.refused, trace.refusal_reason = True, resp.refusal_reason
        else:
            confidence = round(
                min(parsed.confidence or 0.0, 1.0) * 0.5 + max(c.relevance_score for c in final_cites) * 0.5, 4
            )
            resp = AnswerResponse(
                answer=parsed.answer,
                refused=False,
                citations=final_cites,
                retrieved=retrieved,
                confidence=confidence,
                retrieval_summary=summary,
                model=llm.model,
            )
        return self._complete(p, trace, question, resp, groups_used, t_start, cache_key=key, hook=hook)

    # ------------------------------------------------------------------ internals
    def _generate(self, user_prompt: str) -> tuple[LLMResult, LLMAnswer]:
        llm = call_llm(self.provider, SYSTEM_PROMPT, user_prompt)
        try:
            return llm, parse_llm_json(llm.text)
        except (ValueError, ValidationError):
            pass
        # one repair attempt, then give up (caller returns a safe error)
        repaired = call_llm(self.provider, SYSTEM_PROMPT, user_prompt, extra_user=REPAIR_PROMPT)
        merged = LLMResult(
            text=repaired.text,
            prompt_tokens=llm.prompt_tokens + repaired.prompt_tokens,
            completion_tokens=llm.completion_tokens + repaired.completion_tokens,
            model=repaired.model,
            provider=repaired.provider,
        )
        return merged, parse_llm_json(repaired.text)

    def _complete(
        self,
        p: Principal,
        trace: QueryTrace,
        question: str,
        resp: AnswerResponse,
        groups_used: list[str],
        t_start: float,
        *,
        cache_key: str | None,
        hook: Any = None,
    ) -> AnswerResponse:
        trace.total_latency_ms = _ms(t_start)
        resp.performance = Performance(
            total_latency_ms=trace.total_latency_ms,
            retrieval_latency_ms=trace.retrieval_latency_ms,
            rerank_latency_ms=trace.rerank_latency_ms,
            llm_latency_ms=trace.llm_latency_ms,
            prompt_tokens=trace.prompt_tokens,
            completion_tokens=trace.completion_tokens,
            estimated_cost_usd=trace.estimated_cost_usd,
        )
        resp.request_id = request_id_ctx.get()
        if cache_key and not resp.degraded:
            self.cache.put(cache_key, resp.model_dump(mode="json"))
        self._finish(p, trace, question, resp, groups_used, "answered")
        if hook:  # only the FINAL, validated citations are ever streamed as sources
            hook("sources_ready", {"sources": [c.model_dump(mode="json") for c in resp.citations]})
        return resp

    def _failure(
        self,
        p: Principal,
        trace: QueryTrace,
        question: str,
        groups_used: list[str],
        category: str,
        t_start: float,
    ) -> AnswerResponse:
        trace.error_category = category
        trace.total_latency_ms = _ms(t_start)
        resp = AnswerResponse(
            answer=SAFE_ERROR_MESSAGE,
            refused=True,
            refusal_reason="error",
            retrieval_summary=RetrievalSummary(),
            degraded=True,
            performance=Performance(total_latency_ms=trace.total_latency_ms),
            request_id=request_id_ctx.get(),
        )
        trace.refused = True
        self._finish(p, trace, question, resp, groups_used, "error")
        return resp

    def _finish(
        self,
        p: Principal,
        trace: QueryTrace,
        question: str,
        resp: AnswerResponse,
        groups_used: list[str],
        outcome: str,
    ) -> None:
        decision = (
            DECISION_ERROR
            if trace.error_category and not resp.citations
            else DECISION_REFUSED
            if resp.refused
            else DECISION_ALLOWED
        )
        emit(self.db, trace)
        audit_service.record(
            self.db,
            organization_id=p.organization_id,
            user_id=p.user_id,
            event_type="chat_query",
            decision=decision,
            query_text=question,
            document_ids=sorted({str(c.document_id) for c in resp.citations}),
            chunk_ids=[str(c.chunk_id) for c in resp.citations],
            access_groups_used=groups_used,
            metadata={
                "request_id": trace.request_id,
                "outcome": outcome,
                "cache_hit": trace.cache_hit,
                "refusal_reason": resp.refusal_reason,
                "error_category": trace.error_category,
                "injection_suspected": trace.injection_suspected,
                "reranker": trace.reranker,
                "query_hash": short_hash(question),
                "session_id": str(trace.session_id) if trace.session_id else None,
            },
        )
