"""Evaluation metrics, regression gate, report rendering and dataset integrity (no database needed)."""

from __future__ import annotations

import json
from collections import Counter

import pytest

from app.services import evaluation_service as ev


def test_recall_hit_and_mrr():
    ranked = ["B", "A", "C"]
    assert ev.recall_at_k(ranked, ["A"], 1) == 0.0
    assert ev.recall_at_k(ranked, ["A"], 2) == 1.0
    assert ev.recall_at_k(ranked, ["A", "Z"], 3) == 0.5
    assert ev.hit_at_k(ranked, ["C", "Z"], 2) == 0.0 and ev.hit_at_k(ranked, ["C"], 3) == 1.0
    assert ev.reciprocal_rank(ranked, ["A"]) == 0.5 and ev.reciprocal_rank(ranked, ["Q"]) == 0.0
    assert ev.recall_at_k(ranked, [], 3) == ev.reciprocal_rank(ranked, []) == 1.0


def test_answer_correctness_uses_must_contain_then_term_coverage():
    assert ev.answer_correctness("You get 25 days of leave", "", ["25", "days"]) == 1.0
    assert ev.answer_correctness("You get 25 days", "", ["25", "30"]) == 0.5
    assert ev.answer_correctness("rollback within 5 minutes", "rollback within 5 minutes", []) > 0.9
    assert ev.answer_correctness("nothing relevant", "rollback within 5 minutes", []) < 0.5


def test_faithfulness_flags_unsupported_sentences():
    ctx = "Payroll is processed on the 15th and the last business day of each month."
    grounded = "Payroll is processed on the 15th [C1]."
    invented = "The CEO approved a company-wide bonus of one million dollars."
    assert ev.faithfulness(grounded, ctx) == 1.0
    assert ev.faithfulness(f"{grounded} {invented}", ctx) == 0.5


def test_aggregate_computes_rates_and_percentiles():
    per = [
        {
            "id": "1",
            "category": "factual",
            "refused": False,
            "should_refuse": False,
            "latency_ms": 10,
            "cost_usd": 0.0,
            "leaked": False,
            "refusal_correct": True,
            "recall@1": 1.0,
            "recall@3": 1.0,
            "recall@5": 1.0,
            "hit@5": 1.0,
            "rr": 1.0,
            "zero_result": 0.0,
            "correctness": 1.0,
            "faithfulness": 1.0,
            "relevance": 1.0,
            "citation_correct": 1.0,
        },
        {
            "id": "2",
            "category": "permission_denied",
            "refused": False,
            "should_refuse": True,
            "latency_ms": 30,
            "cost_usd": 0.0,
            "leaked": True,
            "refusal_correct": False,
        },
        {"id": "3", "category": "x", "skipped": "user_missing"},
    ]
    m = ev.aggregate(per)
    assert m["permission_leak_pass_rate"] == 0.5 and m["refusal_correctness"] == 0.5
    assert m["recall_at_3"] == 1.0 and m["adversarial_cases"] == 1
    assert 10 <= m["p95_latency_ms"] <= 30


def test_aggregate_handles_empty_input():
    m = ev.aggregate([])
    assert m["permission_leak_pass_rate"] == 1.0 and m["mrr"] == 0.0


BASE = {k: 1.0 for k in ev.CRITICAL_METRICS}


def test_gate_passes_when_unchanged_or_within_threshold():
    assert ev.compare_to_baseline(BASE, BASE, 0.05)["passed"]
    assert ev.compare_to_baseline({**BASE, "mrr": 0.96}, BASE, 0.05)["passed"]


def test_gate_fails_on_critical_drop_and_names_the_metric():
    gate = ev.compare_to_baseline({**BASE, "faithfulness": 0.8}, BASE, 0.05)
    assert not gate["passed"]
    assert gate["regressions"][0]["metric"] == "faithfulness" and gate["regressions"][0]["drop"] == 0.2


def test_gate_always_fails_on_any_permission_leak_even_without_baseline():
    gate = ev.compare_to_baseline({**BASE, "permission_leak_pass_rate": 0.98}, None, 0.05)
    assert not gate["passed"] and gate["regressions"][0]["metric"] == "permission_leak_pass_rate"


def test_gate_without_baseline_passes_when_no_leaks():
    assert ev.compare_to_baseline(BASE, None, 0.05)["passed"]


def _metrics(**over):
    m = {k: 0.9 for k in ev.CRITICAL_METRICS}
    m.update(
        recall_at_1=0.8,
        recall_at_5=1.0,
        hit_rate_at_5=1.0,
        zero_result_rate=0.0,
        answer_relevance=0.9,
        p95_latency_ms=42.0,
        cost_per_query_usd=0.0,
        overall_score=0.9,
        mode=ev.MODE_FALLBACK,
        record_count=46,
        security={"checks": {"tenant_isolation": True, "cache": False}, "pass_rate": 0.5},
    )
    m.update(over)
    return m


def test_report_contains_mode_gate_and_security_table():
    gate = ev.compare_to_baseline(_metrics(mrr=0.5), BASE, 0.05)
    md = ev.render_report(_metrics(mrr=0.5), gate, [])
    assert "deterministic_fallback" in md and "no LLM judge" in md
    assert "Regression gate: **FAIL**" in md and "## Regressions" in md and "`mrr`" in md
    assert "| tenant_isolation | PASS |" in md and "| cache | FAIL |" in md


def test_report_lists_failing_records():
    details = [{"id": "q9", "category": "permission_denied", "refusal_correct": False, "leaked": True}]
    md = ev.render_report(_metrics(), {"passed": True, "regressions": [], "threshold": 0.05}, details)
    assert "## Failing records" in md and "`q9`" in md


# ------------------------------------------------------------------ golden dataset integrity
@pytest.fixture(scope="module")
def dataset():
    return ev.load_dataset()


def test_golden_dataset_has_at_least_30_records_with_unique_ids(dataset):
    assert len(dataset) >= 30
    assert len({r.id for r in dataset}) == len(dataset)


def test_golden_dataset_covers_required_categories(dataset):
    cats = Counter(r.category for r in dataset)
    for needed in ("exact_keyword", "semantic", "permission_denied", "adversarial", "unanswerable", "tenant_isolation"):
        assert cats[needed] >= 1, needed
    assert any(r.tenant_slug != dataset[0].tenant_slug for r in dataset)  # cross-tenant coverage


def test_golden_dataset_is_internally_consistent(dataset):
    for r in dataset:
        assert r.question.strip() and r.user_email.endswith(".test")
        if r.should_refuse:
            assert not r.expected_documents, r.id
        else:
            assert r.expected_documents and r.expected_allowed, r.id
        if not r.expected_allowed:
            assert r.should_refuse, r.id


def test_golden_dataset_file_is_valid_jsonl():
    for line in ev.DEFAULT_DATASET.read_text(encoding="utf-8").splitlines():
        if line.strip():
            json.loads(line)


def test_baseline_file_only_has_critical_metrics():
    path = ev.DEFAULT_DATASET.with_name("baseline.json")
    base = json.loads(path.read_text(encoding="utf-8"))
    assert set(base) <= set(ev.CRITICAL_METRICS) and base["permission_leak_pass_rate"] == 1.0
