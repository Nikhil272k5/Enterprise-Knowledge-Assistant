"""Dense retrieval with pgvector cosine distance. The authorization filter lives in the SQL."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.authz import Principal, chunk_filter_for
from app.db.models import Document, DocumentChunk


@dataclass
class Candidate:
    chunk_id: str
    document_id: str
    document_title: str
    visibility: str
    page_number: int | None
    section_title: str | None
    text: str
    chunk_index: int = 0
    vector_score: float | None = None
    keyword_score: float | None = None
    vector_rank: int | None = None
    keyword_rank: int | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    final_score: float = 0.0
    authorization_reason: str = ""


def vector_search(db: Session, p: Principal, query_embedding: list[float], *, top_k: int) -> list[Candidate]:
    distance = DocumentChunk.embedding.cosine_distance(query_embedding)
    stmt = (
        select(DocumentChunk, Document.title, Document.visibility, distance.label("distance"))
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(chunk_filter_for(p))  # <- authorization enforced inside the database query
        .order_by(distance)
        .limit(top_k)
    )
    out: list[Candidate] = []
    for rank, (chunk, title, visibility, dist) in enumerate(db.execute(stmt).all(), start=1):
        out.append(
            Candidate(
                chunk_id=str(chunk.id),
                document_id=str(chunk.document_id),
                document_title=title,
                visibility=visibility,
                page_number=chunk.page_number,
                section_title=chunk.section_title,
                text=chunk.text,
                chunk_index=chunk.chunk_index,
                vector_score=max(0.0, 1.0 - float(dist)),
                vector_rank=rank,
            )
        )
    return out


def count_authorized_chunks(db: Session, p: Principal) -> int:
    return int(db.scalar(select(func.count()).select_from(DocumentChunk).where(chunk_filter_for(p))) or 0)
