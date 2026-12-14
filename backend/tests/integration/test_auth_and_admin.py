"""Auth lifecycle, RBAC on admin routes, rate limiting and health endpoints."""

from __future__ import annotations

from tests.conftest import DEMO_PASSWORD

REG = {
    "email": "owner@newco.test",
    "password": "Str0ng-Passw0rd!",
    "full_name": "Olive Owner",
    "organization_name": "NewCo",
}


def test_register_creates_new_org_with_admin(client, db_clean):
    r = client.post("/api/v1/auth/register", json=REG)
    assert r.status_code == 201, r.text
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    me = client.get("/api/v1/auth/me", headers=h).json()
    assert me["is_admin"] and me["organization_name"] == "NewCo" and "admin" in me["roles"]


def test_register_rejects_weak_password_and_duplicate_email(client, db_clean):
    assert client.post("/api/v1/auth/register", json={**REG, "password": "short"}).status_code == 422
    assert client.post("/api/v1/auth/register", json=REG).status_code == 201
    assert client.post("/api/v1/auth/register", json=REG).status_code == 409


def test_login_refresh_rotation_and_reuse_detection(client, api):
    r = client.post("/api/v1/auth/login", json={"email": "hr@acme.test", "password": DEMO_PASSWORD})
    assert r.status_code == 200
    first = r.json()["refresh_token"]
    r2 = client.post("/api/v1/auth/refresh", json={"refresh_token": first})
    assert r2.status_code == 200 and r2.json()["refresh_token"] != first
    # the old token is single-use: replaying it fails ...
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": first}).status_code == 401
    # ... and (reuse detection) revokes the descendant too
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": r2.json()["refresh_token"]}).status_code == 401


def test_bad_credentials_are_generic(client, api):
    wrong_pw = client.post("/api/v1/auth/login", json={"email": "hr@acme.test", "password": "nope-nope-nope1A"})
    no_user = client.post("/api/v1/auth/login", json={"email": "ghost@acme.test", "password": "nope-nope-nope1A"})
    assert wrong_pw.status_code == no_user.status_code == 401
    a, b = wrong_pw.json()["error"], no_user.json()["error"]
    assert (a["code"], a["message"]) == (b["code"], b["message"])  # no user-enumeration oracle


def test_missing_or_garbage_token_is_401(client, api):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer abc.def.ghi"}).status_code == 401


def test_me_reports_roles_and_groups(api):
    me = api.get("engineer@acme.test", "/api/v1/auth/me").json()
    assert set(me["groups"]) == {"engineering", "all-employees"}
    assert not me["is_admin"]


def test_non_admin_cannot_use_admin_routes(api):
    h = "employee@acme.test"
    for method, url in [
        ("get", "/api/v1/admin/organization"),
        ("get", "/api/v1/admin/groups"),
        ("get", "/api/v1/audit/logs"),
        ("get", "/api/v1/metrics/overview"),
        ("get", "/api/v1/evaluations/runs"),
    ]:
        assert getattr(api.client, method)(url, headers=api.headers(h)).status_code == 403, url
    assert api.post(h, "/api/v1/evaluations/run", json={}).status_code == 403
    assert api.post(h, "/api/v1/admin/groups", json={"name": "x"}).status_code == 403


def test_admin_manages_groups_users_and_roles(api):
    a = "admin@acme.test"
    g = api.post(a, "/api/v1/admin/groups", json={"name": "legal", "description": "Legal"})
    assert g.status_code == 201
    gid = g.json()["id"]
    u = api.post(
        a,
        "/api/v1/admin/users",
        json={
            "email": "lena@acme.test",
            "password": "Another-Passw0rd1",
            "full_name": "Lena Legal",
            "roles": ["employee"],
            "group_ids": [gid],
        },
    )
    assert u.status_code == 201
    uid = u.json()["id"]
    assert api.post(a, f"/api/v1/admin/users/{uid}/roles", json={"roles": ["employee", "hr"]}).status_code == 200
    org = api.get(a, "/api/v1/admin/organization").json()
    lena = next(x for x in org["users"] if x["email"] == "lena@acme.test")
    assert "legal" in lena["groups"] and "hr" in lena["roles"]


def test_admin_cannot_remove_own_admin_role(api):
    org = api.get("admin@acme.test", "/api/v1/admin/organization").json()
    me = next(x for x in org["users"] if x["email"] == "admin@acme.test")
    r = api.post("admin@acme.test", f"/api/v1/admin/users/{me['id']}/roles", json={"roles": ["employee"]})
    assert r.status_code in (400, 403, 409)


def test_health_and_ready(client, db_clean):
    assert client.get("/health").json() == {"status": "ok"}
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["checks"] == {"database": True, "pgvector": True, "cache": True}


def test_security_headers_and_request_id(client, db_clean):
    r = client.get("/health", headers={"X-Request-ID": "abcdef123456"})
    assert r.headers["X-Request-ID"] == "abcdef123456"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Cache-Control"] == "no-store"


def test_rate_limit_returns_429_with_retry_after(client, db_clean, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_auth_per_minute", 3)
    codes = [
        client.post("/api/v1/auth/login", json={"email": "x@y.test", "password": "whatever-1234A"}).status_code
        for _ in range(5)
    ]
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]
    r = client.post("/api/v1/auth/login", json={"email": "x@y.test", "password": "whatever-1234A"})
    assert "Retry-After" in r.headers
