from app.core.text_utils import estimate_tokens
from app.services.chunking_service import Page, chunk_pages

DOC = (
    """# Policy

## Leave
"""
    + " ".join(f"Sentence number {i} explains the leave rule in some detail." for i in range(120))
    + """

## Travel
Employees must book travel through the portal. Receipts are required.
"""
)


def test_headings_become_section_titles():
    chunks = chunk_pages([Page(DOC)])
    titles = {c.section_title for c in chunks}
    assert {"Leave", "Travel"} <= titles


def test_chunks_respect_size_and_overlap():
    chunks = [c for c in chunk_pages([Page(DOC)]) if c.section_title == "Leave"]
    assert len(chunks) >= 2
    assert all(c.token_count <= 560 for c in chunks)  # ~500 target + tolerance
    # overlap: the start of chunk n+1 repeats words from the end of chunk n
    tail_words = set(chunks[0].text.split()[-30:])
    head_words = set(chunks[1].text.split()[:60])
    assert tail_words & head_words


def test_pdf_page_numbers_preserved():
    pages = [Page("# A\nfirst page text here.", 1), Page("# B\nsecond page text here.", 2)]
    chunks = chunk_pages(pages)
    assert [c.page_number for c in chunks] == [1, 2]


def test_chunk_indexes_are_sequential_and_nonempty():
    chunks = chunk_pages([Page(DOC)])
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(c.text.strip() for c in chunks)
    assert all(c.token_count == estimate_tokens(c.text) for c in chunks)


def test_unmarked_headings_detected():
    text = "1. Scope\nThis policy covers all staff.\n\nRETURN POLICY\nItems may be returned in 30 days."
    chunks = chunk_pages([Page(text)])
    assert any(c.section_title == "1. Scope" for c in chunks)
    assert any(c.section_title == "Return Policy" for c in chunks)


def test_giant_paragraph_is_split():
    big = "word " * 3000
    chunks = chunk_pages([Page(big)])
    assert len(chunks) > 3
    assert all(c.token_count <= 600 for c in chunks)


def test_invalid_overlap_rejected():
    import pytest

    with pytest.raises(ValueError):
        chunk_pages([Page("x y z")], chunk_size=50, overlap=50)


def test_empty_input_yields_no_chunks():
    assert chunk_pages([Page("   \n  ")]) == []
