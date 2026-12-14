"""Tracing: structured JSON log + local trace stored in PostgreSQL; optional Langfuse export."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import log_event
from app.db.models import QueryMetric

logger = logging.getLogger("rag.query")


@dataclass
class QueryTrace:
    """Everything recorded per query. Contains ids/hashes/numbers only - never document text."""

    request_id: str
    organization_id: uuid.UUID
    user_id: uuid.UUID
    session_id: uuid.UUID | None
    query_hash: str
    groups_hash: str
    model: str = ""
    provider: str = ""
    prompt_version: str = ""
    retrieval_config_version: str = ""
    candidate_count: int = 0
    authorized_candidate_count: int = 0
    retrieved_chunk_ids: list[str] = field(default_factory=list)
    retrieved_document_ids: list[str] = field(default_factory=list)
    selected_chunk_ids: list[str] = field(default_factory=list)
    refused: bool = False
    refusal_reason: str | None = None
    cache_hit: bool = False
    reranker: str = "none"
    injection_suspected: bool = False
    retrieval_latency_ms: float = 0.0
    rerank_latency_ms: float = 0.0
    llm_latency_ms: float = 0.0
    total_latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    error_category: str | None = None
    degraded: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        for k in ("organization_id", "user_id", "session_id"):
            d[k] = str(d[k]) if d[k] else None
        return d


def emit(db: Session, t: QueryTrace) -> None:
    """Structured log line + PostgreSQL metrics/trace row (+ Langfuse when configured)."""
    log_event(
        logger,
        "rag_query",
        level=logging.ERROR if t.error_category else logging.INFO,
        **{k: v for k, v in t.to_dict().items()},
    )
    db.add(
        QueryMetric(
            organization_id=t.organization_id,
            user_id=t.user_id,
            query_hash=t.query_hash,
            cache_hit=t.cache_hit,
            retrieval_latency_ms=t.retrieval_latency_ms,
            rerank_latency_ms=t.rerank_latency_ms,
            llm_latency_ms=t.llm_latency_ms,
            total_latency_ms=t.total_latency_ms,
            prompt_tokens=t.prompt_tokens,
            completion_tokens=t.completion_tokens,
            estimated_cost_usd=t.estimated_cost_usd,
            refusal=t.refused,
            error_type=t.error_category,
            model=t.model,
            prompt_version=t.prompt_version,
            retrieval_config_version=t.retrieval_config_version,
            request_id=t.request_id,
            session_id=t.session_id,
            trace=t.to_dict(),
        )
    )
    db.flush()
    if get_settings().langfuse_enabled:
        _export_langfuse(t)


def _export_langfuse(t: QueryTrace) -> None:
    """Best-effort ingestion call; failures never affect the request."""
    s = get_settings()
    try:
        httpx.post(
            f"{s.langfuse_host.rstrip('/')}/api/public/ingestion",
            auth=(s.langfuse_public_key, s.langfuse_secret_key),
            json={
                "batch": [
                    {
                        "id": str(uuid.uuid4()),
                        "type": "trace-create",
                        "timestamp": None,
                        "body": {
                            "id": t.request_id,
                            "name": "rag_query",
                            "userId": str(t.user_id),
                            "sessionId": str(t.session_id) if t.session_id else None,
                            "metadata": {k: v for k, v in t.to_dict().items() if k not in ("user_id", "session_id")},
                        },
                    }
                ]
            },
            timeout=3.0,
        )
    except httpx.HTTPError:
        log_event(logger, "langfuse_export_failed", level=logging.WARNING)
