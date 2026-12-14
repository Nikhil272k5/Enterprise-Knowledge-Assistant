"""Keyword retrieval with PostgreSQL full-text search (OR semantics, ts_rank_cd scoring).

Exact identifiers/codes (e.g. ERR-4172) are additionally matched verbatim with ILIKE so they are
never lost to tokenisation. The same authorization filter as vector search is applied in SQL.
"""

from __future__ import annotations

import re

from sqlalchemy import case, func, literal, or_, select
from sqlalchemy.orm import Session

from app.core.authz import Principal, chunk_filter_for
from app.core.text_utils import STOPWORDS, extract_identifiers
from app.db.models import Document, DocumentChunk
from app.services.vector_search_service import Candidate

_TERM = re.compile(r"[A-Za-z0-9]+")


def build_or_query(question: str) -> str:
    """'a | b | c' tsquery source made only of sanitised alphanumeric terms (injection safe)."""
    terms: list[str] = []
    for t in _TERM.findall(question.lower()):
        if t not in STOPWORDS and len(t) > 1 and t not in terms:
            terms.append(t)
    return " | ".join(terms[:32])


def keyword_search(db: Session, p: Principal, question: str, *, top_k: int) -> list[Candidate]:
    tsq_src = build_or_query(question)
    identifiers = [i for i in extract_identifiers(question) if len(i) >= 4][:5]
    if not tsq_src and not identifiers:
        return []
    clauses = []
    rank_expr = literal(0.0)
    if tsq_src:
        tsquery = func.to_tsquery("english", tsq_src)
        clauses.append(DocumentChunk.tsv.op("@@")(tsquery))
        rank_expr = func.ts_rank_cd(DocumentChunk.tsv, tsquery, 32)
    for ident in identifiers:
        escaped = ident.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        match = DocumentChunk.text.ilike(f"%{escaped}%", escape="\\")
        clauses.append(match)
        rank_expr = rank_expr + case((match, 1.0), else_=0.0)  # exact-identifier boost
    stmt = (
        select(DocumentChunk, Document.title, Document.visibility, rank_expr.label("rank"))
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(chunk_filter_for(p), or_(*clauses))  # <- same authorization filter as vectors
        .order_by(rank_expr.desc(), DocumentChunk.chunk_index)
        .limit(top_k)
    )
    out: list[Candidate] = []
    for rank, (chunk, title, visibility, score) in enumerate(db.execute(stmt).all(), start=1):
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
                keyword_score=float(score or 0.0),
                keyword_rank=rank,
            )
        )
    return out
