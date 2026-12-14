"""Citation construction, quote extraction and validation of model-provided citation ids."""

from __future__ import annotations

import re
import uuid

from app.core.text_utils import tokenize
from app.schemas.rag import Citation
from app.services.vector_search_service import Candidate

QUOTE_MAX_CHARS = 280
_SENT = re.compile(r"(?<=[.!?])\s+")
_CITE_TAG = re.compile(r"\[(C\d+)\]")


def best_quote(question: str, text: str, max_chars: int = QUOTE_MAX_CHARS) -> str:
    """The most query-relevant sentence(s) of the chunk, trimmed to a short excerpt."""
    flat = re.sub(r"\s+", " ", text).strip()
    sentences = [s for s in _SENT.split(flat) if s]
    if not sentences:
        return flat[:max_chars]
    q = set(tokenize(question))
    scored = [(len(q & set(tokenize(s))), -i, s) for i, s in enumerate(sentences)]
    best = max(scored)[2]
    if len(best) > max_chars:
        return best[: max_chars - 1].rstrip() + "…"
    # prepend the previous sentence for context while there is room
    idx = sentences.index(best)
    if idx + 1 < len(sentences) and len(best) + len(sentences[idx + 1]) + 1 <= max_chars:
        best = f"{best} {sentences[idx + 1]}"
    return best


def build_citations(question: str, chunks: list[Candidate]) -> list[Citation]:
    return [
        Citation(
            citation_id=f"C{i}",
            document_id=uuid.UUID(c.document_id),
            document_title=c.document_title,
            page_number=c.page_number,
            section_title=c.section_title,
            chunk_id=uuid.UUID(c.chunk_id),
            quote=best_quote(question, c.text),
            relevance_score=round(c.final_score, 4),
        )
        for i, c in enumerate(chunks, start=1)
    ]


def select_cited(all_citations: list[Citation], cited_ids: list[str]) -> list[Citation]:
    """Keep only citations that exist in the authorized context (invented ids are dropped)."""
    by_id = {c.citation_id: c for c in all_citations}
    seen: list[str] = []
    for cid in cited_ids:
        if cid in by_id and cid not in seen:
            seen.append(cid)
    return [by_id[cid] for cid in seen]


def ids_in_text(answer: str) -> list[str]:
    return _CITE_TAG.findall(answer)


def format_citation(c: Citation) -> str:
    loc = f"p. {c.page_number}" if c.page_number is not None else (c.section_title or "n/a")
    return f"[{c.citation_id}] {c.document_title} ({loc})"
