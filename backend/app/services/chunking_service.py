"""Splits extracted text into ~500-token chunks (75 overlap), preferring headings/sections."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.text_utils import estimate_tokens

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


@dataclass(frozen=True)
class Page:
    """A unit of extracted text. `number` is the PDF page (None for formats without pages)."""

    text: str
    number: int | None = None


@dataclass(frozen=True)
class ChunkData:
    text: str
    page_number: int | None
    section_title: str | None
    token_count: int
    chunk_index: int = 0


def _split_sections(pages: list[Page]) -> list[tuple[str | None, int | None, str]]:
    """-> [(section_title, page_number, body)] using markdown/numbered/ALL-CAPS headings."""
    sections: list[tuple[str | None, int | None, str]] = []
    title: str | None = None
    for page in pages:
        buf: list[str] = []
        for line in page.text.splitlines():
            stripped = line.strip()
            m = _HEADING.match(stripped)
            heading = m.group(2) if m else _plain_heading(stripped)
            if heading:
                _flush(sections, buf, title, page.number)
                title = heading[:300]
            else:
                buf.append(line)
        _flush(sections, buf, title, page.number)
    return sections


def _flush(
    sections: list[tuple[str | None, int | None, str]], buf: list[str], title: str | None, page: int | None
) -> None:
    body = "\n".join(buf).strip()
    if body:
        sections.append((title, page, body))
    buf.clear()


def _plain_heading(line: str) -> str | None:
    """Detect un-marked headings typical of PDF/DOCX text: '1. Scope', 'RETURN POLICY'."""
    if not line or len(line) > 80 or line.endswith((".", ",", ";", ":")) and not line[:1].isdigit():
        return None
    if re.match(r"^\d+(\.\d+)*[.)]?\s+[A-Z][^.!?]{2,70}$", line):
        return line
    if line.isupper() and 3 <= len(line) <= 60 and re.search(r"[A-Z]{3}", line):
        return line.title()
    return None


def _units(body: str) -> list[str]:
    """Paragraphs, then sentences for paragraphs that are larger than a chunk."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    return [re.sub(r"\s+", " ", p) for p in paras]


def _split_long(unit: str, max_tokens: int) -> list[str]:
    if estimate_tokens(unit) <= max_tokens:
        return [unit]
    out: list[str] = []
    cur = ""
    for sent in _SENTENCE_SPLIT.split(unit):
        if estimate_tokens(sent) > max_tokens:  # last resort: hard split on words
            if cur:
                out.append(cur)
                cur = ""
            part: list[str] = []
            for word in sent.split():
                if part and estimate_tokens(" ".join([*part, word])) > max_tokens:
                    out.append(" ".join(part))
                    part = []
                part.append(word)
            if part:
                out.append(" ".join(part))
            continue
        if cur and estimate_tokens(cur + " " + sent) > max_tokens:
            out.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        out.append(cur)
    return out


def _tail_overlap(text: str, overlap_tokens: int) -> str:
    """Last ~overlap_tokens of `text`, snapped to a sentence/word boundary."""
    if overlap_tokens <= 0:
        return ""
    words = text.split()
    take = max(1, int(overlap_tokens * 1.3))
    tail = " ".join(words[-take:])
    m = _SENTENCE_SPLIT.search(tail)
    return tail[m.end() :] if m and m.end() < len(tail) - 20 else tail


def chunk_pages(
    pages: list[Page],
    *,
    chunk_size: int | None = None,
    overlap: int | None = None,
) -> list[ChunkData]:
    s = get_settings()
    size = chunk_size or s.chunk_size_tokens
    ovl = s.chunk_overlap_tokens if overlap is None else overlap
    if ovl >= size:
        raise ValueError("overlap must be smaller than chunk size")

    chunks: list[ChunkData] = []
    for title, page_no, body in _split_sections(pages):
        pieces: list[str] = []
        for unit in _units(body):
            pieces.extend(_split_long(unit, size))
        cur = ""
        for piece in pieces:
            candidate = f"{cur}\n\n{piece}".strip() if cur else piece
            if cur and estimate_tokens(candidate) > size:
                chunks.append(_make(cur, page_no, title))
                carry = _tail_overlap(cur, ovl)
                cur = f"{carry}\n\n{piece}".strip() if carry else piece
                if estimate_tokens(cur) > size:  # overlap + piece too big: drop the overlap
                    cur = piece
            else:
                cur = candidate
        if cur.strip():
            chunks.append(_make(cur, page_no, title))
    return [ChunkData(c.text, c.page_number, c.section_title, c.token_count, i) for i, c in enumerate(chunks)]


def _make(text: str, page: int | None, title: str | None) -> ChunkData:
    text = text.strip()
    return ChunkData(text=text, page_number=page, section_title=title, token_count=estimate_tokens(text))
