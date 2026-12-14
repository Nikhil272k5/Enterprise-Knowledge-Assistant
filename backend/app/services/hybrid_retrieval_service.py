"""Hybrid retrieval: Reciprocal Rank Fusion, diversity, dedup and context assembly."""

from __future__ import annotations

from dataclasses import replace

from app.core.config import get_settings
from app.core.text_utils import estimate_tokens, jaccard, shingles
from app.services.vector_search_service import Candidate


def rrf_fuse(vector: list[Candidate], keyword: list[Candidate], *, k: int = 60) -> list[Candidate]:
    """RRF_score = sum over result lists of 1 / (k + rank). Rank is 1-based."""
    if k <= 0:
        raise ValueError("k must be positive")
    merged: dict[str, Candidate] = {}
    for c in vector:
        m = merged.setdefault(c.chunk_id, replace(c))
        m.vector_score, m.vector_rank = c.vector_score, c.vector_rank
        m.rrf_score += 1.0 / (k + (c.vector_rank or 0))
    for c in keyword:
        m = merged.setdefault(c.chunk_id, replace(c))
        m.keyword_score, m.keyword_rank = c.keyword_score, c.keyword_rank
        m.rrf_score += 1.0 / (k + (c.keyword_rank or 0))
    return sorted(merged.values(), key=lambda c: (-c.rrf_score, c.chunk_id))


def dedupe_overlapping(candidates: list[Candidate], *, threshold: float = 0.6) -> list[Candidate]:
    """Drop chunks that mostly repeat an already-kept chunk (overlap windows / near duplicates)."""
    kept: list[Candidate] = []
    sigs: list[set[str]] = []
    for c in candidates:
        sig = shingles(c.text)
        if any(jaccard(sig, s) >= threshold for s in sigs):
            continue
        kept.append(c)
        sigs.append(sig)
    return kept


def assemble_context(
    ranked: list[Candidate], *, max_chunks: int, token_limit: int, max_per_doc: int
) -> list[Candidate]:
    """Pick <= max_chunks respecting the token budget, preferring diversity across documents."""
    deduped = dedupe_overlapping(ranked)
    per_doc: dict[str, int] = {}
    chosen: list[Candidate] = []
    deferred: list[Candidate] = []
    used = 0

    def take(c: Candidate) -> bool:
        nonlocal used
        t = estimate_tokens(c.text)
        if used + t > token_limit and chosen:
            return False
        chosen.append(c)
        per_doc[c.document_id] = per_doc.get(c.document_id, 0) + 1
        used += t
        return True

    for c in deduped:  # pass 1: at most one chunk per document (diversity)
        if len(chosen) >= max_chunks:
            break
        if per_doc.get(c.document_id, 0) == 0:
            take(c)
        else:
            deferred.append(c)
    for c in deferred:  # pass 2: fill remaining slots, capped per document
        if len(chosen) >= max_chunks:
            break
        if per_doc.get(c.document_id, 0) < max_per_doc:
            take(c)
    chosen.sort(key=lambda c: -c.final_score)
    return chosen


def top_candidates_for_rerank(fused: list[Candidate]) -> list[Candidate]:
    return fused[: get_settings().rerank_top_n]
