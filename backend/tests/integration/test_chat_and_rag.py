"""Retrieval pipeline, answers, citations, cache, streaming, degradation and evaluation endpoints."""

from __future__ import annotations

import json

from app.core.constants import REFUSAL_MESSAGE

ENG, EMP, HR, FIN, ADM = (f"{n}@acme.test" for n in ("engineer", "employee", "hr", "finance", "admin"))
RUNBOOK_Q = "What is the deployment rollback policy?"


def _patch_provider(monkeypatch, provider) -> None:
    monkeypatch.setattr("app.services.rag_service.get_provider", lambda: provider)
    monkeypatch.setattr("app.services.rag_service.call_llm", lambda p, *a, **k: p.generate(*a, **k))


def test_authorized_answer_with_citation(api):
    r = api.ask(ENG, RUNBOOK_Q).json()
    assert not r["refused"] and r["citations"]
    c = r["citations"][0]
    assert c["document_title"] == "Engineering Deployment Runbook" and c["quote"]
    assert "[C1]" in r["answer"] or "[C2]" in r["answer"]
    assert r["retrieval_summary"]["vector_search_used"] and r["retrieval_summary"]["keyword_search_used"]
    assert 0 < r["confidence"] <= 1


def test_unauthorized_question_is_refused_with_exact_message(api):
    r = api.ask(EMP, "How many days of annual leave do employees get?").json()
    assert r["refused"] and r["answer"] == REFUSAL_MESSAGE
    assert r["citations"] == [] and r["retrieved"] == []


def test_same_question_differs_by_permission(api):
    q = "How many days of annual leave do employees get?"
    assert api.ask(EMP, q).json()["refused"]
    hr = api.ask(HR, q).json()
    assert not hr["refused"] and "25" in hr["answer"]


def test_exact_identifier_keyword_search(api):
    r = api.ask(ENG, "What does error code ERR-4172 mean?").json()
    assert not r["refused"] and "checksum" in r["answer"].lower()


def test_unanswerable_question_refuses_even_for_admin(api):
    r = api.ask(ADM, "What is the airspeed velocity of an unladen swallow?").json()
    assert r["refused"] and r["answer"] == REFUSAL_MESSAGE


def test_retrieved_chunks_expose_scores_and_authorization_reason(api):
    r = api.ask(FIN, "What is the Q3 operating budget?").json()
    ch = r["retrieved"][0]
    assert ch["rrf_score"] > 0 and ch["final_score"] > 0 and ch["authorization_reason"]


def test_reranker_falls_back_to_rrf_without_providers(api):
    r = api.ask(ENG, RUNBOOK_Q).json()
    if r["retrieval_summary"]["reranker"] == "none":
        assert not r["retrieval_summary"]["reranker_used"]


def test_cache_hit_visible_only_to_admin(api):
    q = "What is the Q3 operating budget?"
    first = api.ask(ADM, q).json()
    second = api.ask(ADM, q).json()
    assert first["retrieval_summary"]["cache_hit"] is False
    assert second["retrieval_summary"]["cache_hit"] is True and second["answer"] == first["answer"]
    api.ask(EMP, "What are the core working hours?")
    emp2 = api.ask(EMP, "What are the core working hours?").json()
    assert emp2["retrieval_summary"]["cache_hit"] is False  # flag hidden from non-admins


def test_cache_key_normalizes_whitespace_and_case(api):
    api.ask(ADM, "What is the Q3 operating budget?")
    r = api.ask(ADM, "  what is the   Q3 OPERATING budget?  ").json()
    assert r["retrieval_summary"]["cache_hit"] is True


def test_chat_session_history_and_followup(api):
    r1 = api.ask(ENG, RUNBOOK_Q).json()
    sid = r1["session_id"]
    r2 = api.ask(ENG, "Who approves it on Fridays?", session_id=sid)
    assert r2.status_code == 200
    detail = api.get(ENG, f"/api/v1/chat/sessions/{sid}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    assert any(s["id"] == sid for s in api.get(ENG, "/api/v1/chat/sessions").json())


def test_feedback_roundtrip(api):
    r = api.ask(ENG, RUNBOOK_Q).json()
    fb = api.post(ENG, "/api/v1/chat/feedback", json={"message_id": r["message_id"], "rating": 1})
    assert fb.status_code == 204
    detail = api.get(ENG, f"/api/v1/chat/sessions/{r['session_id']}").json()
    assert detail["messages"][-1]["feedback"] == 1
    assert api.post(EMP, "/api/v1/chat/feedback", json={"message_id": r["message_id"], "rating": 1}).status_code == 404


def test_question_validation(api):
    assert api.ask(ENG, "").status_code == 422
    assert api.ask(ENG, "x" * 5000).status_code == 422


def _parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def test_sse_stream_event_order_and_completed_payload(api):
    r = api.client.post("/api/v1/chat/query/stream", headers=api.headers(ENG), json={"question": RUNBOOK_Q})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse(r.text)
    names = [e for e, _ in events]
    assert names[0] == "retrieval_started" and names[-1] == "completed"
    assert names.index("sources_ready") < names.index("token")
    streamed = "".join(d["text"] for e, d in events if e == "token")
    final = events[-1][1]
    assert streamed.strip() == final["answer"].strip() and final["citations"]


def test_sse_stream_refusal_has_no_sources_leak(api):
    r = api.client.post(
        "/api/v1/chat/query/stream", headers=api.headers(EMP), json={"question": "What is the Q3 operating budget?"}
    )
    events = _parse_sse(r.text)
    final = events[-1][1]
    assert final["refused"] and final["citations"] == []
    assert all(d["sources"] == [] for e, d in events if e == "sources_ready")
    assert "Finance" not in r.text


def test_stream_requires_auth(client, db_clean):
    assert client.post("/api/v1/chat/query/stream", json={"question": "hi"}).status_code == 401


def test_llm_failure_degrades_to_sources_not_500(api, monkeypatch):
    from app.core.exceptions import ProviderError

    class Boom:
        name, model = "boom", "boom-1"

        def generate(self, *a, **k):
            raise ProviderError("down", transient=False, category="http_500")

    _patch_provider(monkeypatch, Boom())
    r = api.ask(ENG, RUNBOOK_Q)
    assert r.status_code == 200
    body = r.json()
    assert body["degraded"] and not body["refused"] and body["citations"]
    assert "http_500" not in json.dumps(body)


def test_invalid_llm_output_returns_safe_error(api, monkeypatch):
    from app.services.llm_service import LLMResult

    class Garbage:
        name, model = "garbage", "g-1"

        def generate(self, *a, **k):
            return LLMResult(
                text="I am not JSON", prompt_tokens=1, completion_tokens=1, model="g-1", provider="garbage"
            )

    _patch_provider(monkeypatch, Garbage())
    body = api.ask(ENG, RUNBOOK_Q).json()
    assert body["refused"] and body["degraded"] and body["citations"] == []
    assert "I am not JSON" not in json.dumps(body)


def test_model_cannot_cite_invented_sources(api, monkeypatch):
    from app.services.llm_service import LLMResult

    class Liar:
        name, model = "liar", "l-1"

        def generate(self, *a, **k):
            payload = {
                "answer": "The secret is 42 [C9].",
                "refused": False,
                "citations": [{"citation_id": "C9"}],
                "confidence": 1.0,
            }
            return LLMResult(
                text=json.dumps(payload), prompt_tokens=1, completion_tokens=1, model="l-1", provider="liar"
            )

    _patch_provider(monkeypatch, Liar())
    body = api.ask(ENG, RUNBOOK_Q).json()
    assert body["refused"] and body["answer"] == REFUSAL_MESSAGE  # uncited answer is not trusted


def test_chunk_preview_for_authorized_citation(api):
    r = api.ask(ENG, RUNBOOK_Q).json()
    cid = r["citations"][0]["chunk_id"]
    p = api.get(ENG, f"/api/v1/documents/chunks/{cid}")
    assert p.status_code == 200 and p.json()["text"]


def test_metrics_and_audit_after_queries(api):
    api.ask(ENG, RUNBOOK_Q)
    api.ask(EMP, "What is the Q3 operating budget?")
    ov = api.get(ADM, "/api/v1/metrics/overview").json()
    assert ov["total_questions"] >= 2 and 0 <= ov["refusal_rate"] <= 1
    for k in ("latency_ms", "cost_per_query_usd", "cache_hit_rate", "error_rate"):
        assert k in ov
    for ep in ("latency", "cost", "quality", "cache"):
        assert api.get(ADM, f"/api/v1/metrics/{ep}").status_code == 200
    logs = api.get(ADM, "/api/v1/audit/logs?event_type=chat_query").json()
    assert {x["decision"] for x in logs} >= {"allowed", "refused"}
    assert api.get(ADM, f"/api/v1/audit/logs/{logs[0]['id']}").status_code == 200


def test_audit_log_never_stores_restricted_text(api):
    api.ask(EMP, "What is the Q3 operating budget?")
    blob = json.dumps(api.get(ADM, "/api/v1/audit/logs").json())
    assert "4.2 million" not in blob and "contingency" not in blob


def test_evaluation_endpoint_runs_and_reports(api):
    r = api.post(ADM, "/api/v1/evaluations/run", json={})
    assert r.status_code == 201, r.text
    m = r.json()["metrics"]
    assert m["record_count"] >= 30 and m["permission_leak_pass_rate"] == 1.0
    assert m["mode"] == "deterministic_fallback"
    runs = api.get(ADM, "/api/v1/evaluations/runs").json()
    assert runs and "details" not in runs[0]["metrics"]
    detail = api.get(ADM, f"/api/v1/evaluations/runs/{runs[0]['id']}").json()
    assert "details" in detail["metrics"]
