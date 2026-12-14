"""Document, chat, answer and evaluation schemas (the public API contract)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- documents
class DocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    original_filename: str
    file_type: str
    status: str
    status_detail: str | None = None
    visibility: str
    group_ids: list[uuid.UUID] = []
    group_names: list[str] = []
    uploaded_by_user_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime
    chunk_count: int | None = None


class DocumentStatusOut(BaseModel):
    id: uuid.UUID
    status: str
    status_detail: str | None = None
    chunk_count: int


class PermissionsRequest(_Model):
    group_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    visibility: Literal["restricted", "public"] = "restricted"


class ChunkPreviewOut(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    page_number: int | None
    section_title: str | None
    text: str


# ---------------------------------------------------------------- chat
class SessionCreate(_Model):
    title: str = Field(default="New chat", min_length=1, max_length=200)


class SessionOut(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    answer_metadata: dict[str, Any] | None = None
    feedback: int | None = None
    created_at: datetime


class SessionDetailOut(SessionOut):
    messages: list[MessageOut]


class QueryRequest(_Model):
    question: str = Field(min_length=1, max_length=4000)
    session_id: uuid.UUID | None = None


class FeedbackRequest(_Model):
    message_id: uuid.UUID
    rating: Literal[-1, 1]
    comment: str | None = Field(default=None, max_length=1000)


class Citation(BaseModel):
    citation_id: str
    document_id: uuid.UUID
    document_title: str
    page_number: int | None = None
    section_title: str | None = None
    chunk_id: uuid.UUID
    quote: str
    relevance_score: float = 0.0


class RetrievalSummary(BaseModel):
    candidate_count: int = 0
    authorized_candidate_count: int = 0
    returned_chunk_count: int = 0
    vector_search_used: bool = True
    keyword_search_used: bool = True
    reranker_used: bool = False
    reranker: str = "none"
    cache_hit: bool = False


class RetrievedChunk(BaseModel):
    """Structured retrieval result (authorized chunks only; excerpt, not the full chunk)."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    page_number: int | None = None
    section_title: str | None = None
    vector_score: float | None = None
    keyword_score: float | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    final_score: float = 0.0
    excerpt: str
    authorization_reason: str


class Performance(BaseModel):
    total_latency_ms: float = 0.0
    retrieval_latency_ms: float = 0.0
    rerank_latency_ms: float = 0.0
    llm_latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0


class AnswerResponse(BaseModel):
    answer: str
    refused: bool
    refusal_reason: str | None = None
    citations: list[Citation] = []
    retrieved: list[RetrievedChunk] = []

    confidence: float = 0.0
    retrieval_summary: RetrievalSummary = RetrievalSummary()
    performance: Performance = Performance()
    session_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    request_id: str | None = None
    model: str | None = None
    degraded: bool = False


class LLMCitationRef(BaseModel):
    citation_id: str = Field(max_length=20)


class LLMAnswer(BaseModel):
    """Strict contract for what the model must return (validated before anything is trusted)."""

    model_config = ConfigDict(extra="ignore")

    answer: str = Field(max_length=6000)
    refused: bool = False
    refusal_reason: str | None = Field(default=None, max_length=500)
    citations: list[LLMCitationRef] = []
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


# ---------------------------------------------------------------- audit / eval
class AuditLogOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID | None
    event_type: str
    query_text: str | None
    document_ids: list[str]
    chunk_ids: list[str]
    access_groups_used: list[str]
    decision: str
    metadata: dict[str, Any]
    created_at: datetime


class EvaluationRunOut(BaseModel):
    id: uuid.UUID
    git_sha: str | None
    config: dict[str, Any]
    metrics: dict[str, Any]
    started_at: datetime
    finished_at: datetime | None
    status: str


class EvaluationRunRequest(_Model):
    dataset: Literal["golden"] = "golden"
    use_llm_judge: bool = False
