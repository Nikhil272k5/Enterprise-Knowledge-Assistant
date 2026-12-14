"""Upload validation, ingestion for every supported format, permissions and document lifecycle."""

from __future__ import annotations

import io

import pytest

A = "admin@acme.test"
SAMPLE = (
    "# Travel Policy\n\n## Flights\nEconomy class is required for flights under 6 hours. "
    "Business class needs VP approval.\n\n## Hotels\nHotel stays are capped at 200 dollars per night."
)


def _upload(api, name: str, data: bytes, ctype: str, *, email: str = A, **form):
    return api.client.post(
        "/api/v1/documents/upload",
        headers=api.headers(email),
        files={"file": (name, data, ctype)},
        data=form,
    )


def _pdf_bytes() -> bytes:
    import fitz

    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Cover page. Intro text about Zephyr onboarding.")
    page2 = doc.new_page()
    page2.insert_text((72, 72), "Zephyr badge replacement costs 40 dollars and takes 3 days.")
    out = doc.tobytes()
    doc.close()
    return out


def _docx_bytes() -> bytes:
    import docx

    d = docx.Document()
    d.add_heading("Parking Policy", 1)
    d.add_paragraph("Visitor parking is free for the first two hours.")
    d.add_heading("Permits", 2)
    d.add_paragraph("Employee permits cost 15 dollars per month.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize(
    ("name", "ctype", "data_fn"),
    [
        ("travel.md", "text/markdown", lambda: SAMPLE.encode()),
        ("travel.txt", "text/plain", lambda: SAMPLE.encode()),
        ("zephyr.pdf", "application/pdf", _pdf_bytes),
        ("parking.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", _docx_bytes),
    ],
)
def test_upload_ingests_every_supported_format(api, name, ctype, data_fn):
    r = _upload(api, name, data_fn(), ctype)
    assert r.status_code == 202, r.text
    doc_id = r.json()["id"]
    st = api.get(A, f"/api/v1/documents/{doc_id}/status").json()
    assert st["status"] == "ready" and st["chunk_count"] >= 1


def test_pdf_chunks_keep_page_numbers(api):
    doc_id = _upload(api, "zephyr.pdf", _pdf_bytes(), "application/pdf").json()["id"]
    res = api.ask(A, "How much does a Zephyr badge replacement cost?").json()
    assert not res["refused"]
    cite = next(c for c in res["citations"] if c["document_id"] == doc_id)
    assert cite["page_number"] == 2


def test_uploaded_document_defaults_to_restricted_and_hidden_from_others(api):
    r = _upload(api, "travel.md", SAMPLE.encode(), "text/markdown")
    assert r.json()["visibility"] == "restricted" and r.json()["group_ids"] == []
    doc_id = r.json()["id"]
    assert api.get("employee@acme.test", f"/api/v1/documents/{doc_id}").status_code == 404
    titles = [d["id"] for d in api.get("employee@acme.test", "/api/v1/documents").json()]
    assert doc_id not in titles
    res = api.ask("employee@acme.test", "How many dollars per night are hotel stays capped at?").json()
    assert res["refused"]


def test_group_assignment_makes_document_visible(api):
    groups = api.get(A, "/api/v1/admin/groups").json()
    allg = next(g["id"] for g in groups if g["name"] == "all-employees")
    r = _upload(api, "travel.md", SAMPLE.encode(), "text/markdown", group_ids=allg)
    assert r.status_code == 202
    res = api.ask("employee@acme.test", "How many dollars per night are hotel stays capped at?").json()
    assert not res["refused"] and "200" in res["answer"]


def test_set_permissions_endpoint_and_cache_invalidation(api):
    groups = {g["name"]: g["id"] for g in api.get(A, "/api/v1/admin/groups").json()}
    doc_id = _upload(api, "travel.md", SAMPLE.encode(), "text/markdown", group_ids=groups["all-employees"]).json()["id"]
    q = "How many dollars per night are hotel stays capped at?"
    assert not api.ask("employee@acme.test", q).json()["refused"]  # warms the cache
    r = api.post(
        A,
        f"/api/v1/documents/{doc_id}/permissions",
        json={"group_ids": [groups["finance"]], "visibility": "restricted"},
    )
    assert r.status_code == 200
    assert api.ask("employee@acme.test", q).json()["refused"]  # stale cache must not survive


def test_delete_document_removes_it_from_retrieval(api):
    groups = {g["name"]: g["id"] for g in api.get(A, "/api/v1/admin/groups").json()}
    doc_id = _upload(api, "travel.md", SAMPLE.encode(), "text/markdown", group_ids=groups["all-employees"]).json()["id"]
    q = "How many dollars per night are hotel stays capped at?"
    assert not api.ask("employee@acme.test", q).json()["refused"]
    assert api.client.delete(f"/api/v1/documents/{doc_id}", headers=api.headers(A)).status_code == 204
    assert api.ask("employee@acme.test", q).json()["refused"]
    assert api.get(A, f"/api/v1/documents/{doc_id}").status_code == 404


def test_duplicate_upload_is_rejected(api):
    assert _upload(api, "a.md", SAMPLE.encode(), "text/markdown").status_code == 202
    assert _upload(api, "b.md", SAMPLE.encode(), "text/markdown").status_code == 409


@pytest.mark.parametrize(
    ("name", "data", "ctype", "code"),
    [
        ("evil.exe", b"MZ....", "application/octet-stream", 415),
        ("fake.pdf", b"not really a pdf", "application/pdf", 415),
        ("fake.docx", b"not a zip", "application/octet-stream", 415),
        ("empty.txt", b"", "text/plain", 415),
        ("bin.txt", b"abc\x00def", "text/plain", 415),
        ("mismatch.pdf", b"%PDF-1.4 x", "text/html", 415),
    ],
)
def test_upload_validation_rejects_bad_files(api, name, data, ctype, code):
    assert _upload(api, name, data, ctype).status_code == code


def test_oversized_upload_is_rejected(api, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    r = _upload(api, "big.txt", b"a" * (1024 * 1024 + 10), "text/plain")
    assert r.status_code == 413


def test_non_admin_cannot_upload_or_change_permissions(api):
    assert _upload(api, "x.md", SAMPLE.encode(), "text/markdown", email="hr@acme.test").status_code == 403
    docs = api.get(A, "/api/v1/documents").json()
    r = api.post("hr@acme.test", f"/api/v1/documents/{docs[0]['id']}/permissions", json={"group_ids": []})
    assert r.status_code == 403


def test_upload_with_foreign_group_is_404(api):
    import uuid

    r = _upload(api, "x.md", SAMPLE.encode(), "text/markdown", group_ids=str(uuid.uuid4()))
    assert r.status_code == 404


def test_path_traversal_filename_is_sanitized(api):
    r = _upload(api, "../../etc/passwd.md", SAMPLE.encode(), "text/markdown")
    assert r.status_code == 202 and "/" not in r.json()["original_filename"]


def test_empty_text_document_fails_ingestion_with_safe_status(api):
    r = _upload(api, "blank.txt", b"   \n\n  ", "text/plain")
    assert r.status_code == 202
    st = api.get(A, f"/api/v1/documents/{r.json()['id']}/status").json()
    assert st["status"] == "failed" and "Traceback" not in (st["status_detail"] or "")


def test_listing_scoped_by_permission(api):
    eng = {d["title"] for d in api.get("engineer@acme.test", "/api/v1/documents").json()}
    assert "Engineering Deployment Runbook" in eng and "Finance Payroll Procedures" not in eng
    admin = {d["title"] for d in api.get(A, "/api/v1/documents").json()}
    assert {"Finance Payroll Procedures", "HR Leave and Benefits Policy"} <= admin
