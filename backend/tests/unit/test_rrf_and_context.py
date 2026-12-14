import pytest

from app.services.hybrid_retrieval_service import assemble_context, dedupe_overlapping, rrf_fuse
from app.services.vector_search_service import Candidate


def cand(cid, doc="d1", text=None, v_rank=None, k_rank=None, final=0.5):
    return Candidate(
        chunk_id=cid,
        document_id=doc,
        document_title=doc,
        visibility="restricted",
        page_number=None,
        section_title=None,
        text=text or f"unique text for {cid} " + cid * 5,
        vector_rank=v_rank,
        keyword_rank=k_rank,
        vector_score=0.5 if v_rank else None,
        keyword_score=0.5 if k_rank else None,
        final_score=final,
    )


def test_rrf_formula_matches_definition():
    vec = [cand("a", v_rank=1), cand("b", v_rank=2)]
    kw = [cand("b", k_rank=1), cand("c", k_rank=2)]
    out = {c.chunk_id: c for c in rrf_fuse(vec, kw, k=60)}
    assert out["a"].rrf_score == pytest.approx(1 / 61)
    assert out["b"].rrf_score == pytest.approx(1 / 62 + 1 / 61)
    assert out["c"].rrf_score == pytest.approx(1 / 62)


def test_rrf_ranks_items_in_both_lists_first():
    vec = [cand("a", v_rank=1), cand("b", v_rank=2)]
    kw = [cand("b", k_rank=1)]
    assert [c.chunk_id for c in rrf_fuse(vec, kw)][0] == "b"


def test_rrf_keeps_both_scores_and_handles_empty_lists():
    out = rrf_fuse([cand("a", v_rank=1)], [cand("a", k_rank=3)])
    assert len(out) == 1 and out[0].vector_score and out[0].keyword_score
    assert rrf_fuse([], []) == []


def test_rrf_k_is_configurable_and_validated():
    low = rrf_fuse([cand("a", v_rank=1)], [], k=1)[0].rrf_score
    high = rrf_fuse([cand("a", v_rank=1)], [], k=100)[0].rrf_score
    assert low > high
    with pytest.raises(ValueError):
        rrf_fuse([], [], k=0)


def test_dedupe_drops_near_duplicates():
    t = "the quick brown fox jumps over the lazy dog near the river bank today"
    kept = dedupe_overlapping(
        [
            cand("a", text=t),
            cand("b", text=t + " again"),
            cand("c", text="entirely different content about payroll cycles and tax"),
        ]
    )
    assert [c.chunk_id for c in kept] == ["a", "c"]


def test_context_assembly_limits_and_prefers_diversity():
    pool = [cand(f"x{i}", doc="d1", final=0.9 - i * 0.01) for i in range(4)] + [
        cand("y0", doc="d2", final=0.5),
        cand("z0", doc="d3", final=0.4),
    ]
    out = assemble_context(pool, max_chunks=3, token_limit=10_000, max_per_doc=2)
    docs = {c.document_id for c in out}
    assert len(out) == 3 and docs == {"d1", "d2", "d3"}


def test_context_assembly_enforces_token_budget_and_per_doc_cap():
    big = "alpha beta gamma delta " * 200
    pool = [cand(f"a{i}", doc="d1", text=big + str(i) * 50) for i in range(5)]
    out = assemble_context(pool, max_chunks=5, token_limit=1500, max_per_doc=2)
    assert 1 <= len(out) <= 2
