"""Shared fixtures. Integration tests run against a REAL PostgreSQL+pgvector (and Redis when set).

Resolution order for the test database:
  1. TEST_DATABASE_URL env var (CI service container / local dev container)
  2. Testcontainers (pgvector/pgvector:pg16) when a Docker daemon is available
Integration tests are skipped (not faked) when neither is available.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import pytest

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-test-secret-key-test-secret")
os.environ.setdefault("STORAGE_PATH", os.path.join(os.path.dirname(__file__), ".storage"))
os.environ.setdefault("RATE_LIMIT_IP_PER_MINUTE", "100000")
os.environ.setdefault("RATE_LIMIT_AUTH_PER_MINUTE", "100000")
os.environ.setdefault("RATE_LIMIT_CHAT_PER_MINUTE", "100000")
os.environ.setdefault("RATE_LIMIT_UPLOAD_PER_HOUR", "100000")
for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "COHERE_API_KEY", "LANGFUSE_PUBLIC_KEY"):
    os.environ[k] = ""  # tests must be hermetic: deterministic local fallbacks only
os.environ["REDIS_URL"] = ""

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402

_ADMIN_URL: str | None = None
_container = None


def _start_database() -> str | None:
    global _container
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        return url
    try:
        from testcontainers.postgres import PostgresContainer

        _container = PostgresContainer(
            "pgvector/pgvector:pg16",
            username="postgres",
            password="postgres",
            dbname="eka_test",
            driver="psycopg",
        )
        _container.start()
        return _container.get_connection_url()
    except Exception:  # noqa: BLE001 - no Docker => integration tests skip
        return None


@pytest.fixture(scope="session")
def admin_engine() -> Iterator[Engine]:
    global _ADMIN_URL
    _ADMIN_URL = _start_database()
    if not _ADMIN_URL:
        pytest.skip("No PostgreSQL/pgvector available (set TEST_DATABASE_URL or start Docker)")
    engine = create_engine(_ADMIN_URL, isolation_level="AUTOCOMMIT")
    with engine.connect() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    from alembic import command
    from alembic.config import Config

    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "app", "db", "migrations"))
    cfg.set_main_option("sqlalchemy.url", _ADMIN_URL.replace("%", "%%"))
    command.upgrade(cfg, "head")
    yield engine
    engine.dispose()
    if _container is not None:
        _container.stop()


@pytest.fixture(scope="session")
def app_engine(admin_engine: Engine) -> Iterator[Engine]:
    """Runtime engine using a NON-superuser role, so Row Level Security is really enforced."""
    with admin_engine.connect() as c:
        c.execute(text("DROP ROLE IF EXISTS eka_app"))
        c.execute(text("CREATE ROLE eka_app LOGIN PASSWORD 'eka_app_pw' NOSUPERUSER NOBYPASSRLS"))
        c.execute(text("GRANT USAGE ON SCHEMA public TO eka_app"))
        c.execute(text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO eka_app"))
    url = admin_engine.url.set(username="eka_app", password="eka_app_pw")
    engine = create_engine(url, pool_pre_ping=True, future=True)
    from app.db.session import set_engine

    set_engine(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def db_clean(admin_engine: Engine, app_engine: Engine) -> Iterator[None]:
    """Empty every tenant table before each test (roles are reference data and are kept)."""
    from app.core.kv import MemoryStore, SafeStore, set_store

    set_store(SafeStore(MemoryStore()))
    with admin_engine.connect() as c:
        c.execute(
            text(
                "TRUNCATE organizations, users, user_roles, document_access_groups, user_groups, "
                "documents, document_group_permissions, document_chunks, chat_sessions, chat_messages, "
                "audit_logs, evaluation_runs, query_metrics, refresh_tokens CASCADE"
            )
        )
    yield


@pytest.fixture()
def client(db_clean: None):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


def new_id() -> uuid.UUID:
    return uuid.uuid4()


DEMO_PASSWORD = "Demo-Passw0rd-123"


@pytest.fixture()
def seeded(db_clean: None):
    """Acme (5 users, 4 groups, 6 docs) + Globex, ingested with the offline embedder."""
    from app.db.session import session_scope
    from app.demo.seed import seed_demo

    with session_scope() as db:
        acme, globex = seed_demo(db, password=DEMO_PASSWORD)
    return acme, globex


class Api:
    """Thin test helper around TestClient that logs users in and caches their bearer headers."""

    def __init__(self, client) -> None:
        self.client = client
        self._h: dict[str, dict[str, str]] = {}

    def headers(self, email: str, password: str = DEMO_PASSWORD) -> dict[str, str]:
        if email not in self._h:
            r = self.client.post("/api/v1/auth/login", json={"email": email, "password": password})
            assert r.status_code == 200, r.text
            self._h[email] = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return self._h[email]

    def ask(self, email: str, question: str, **kw):
        return self.client.post("/api/v1/chat/query", json={"question": question, **kw}, headers=self.headers(email))

    def get(self, email: str, url: str, **kw):
        return self.client.get(url, headers=self.headers(email), **kw)

    def post(self, email: str, url: str, **kw):
        return self.client.post(url, headers=self.headers(email), **kw)


@pytest.fixture()
def api(client, seeded) -> Api:
    return Api(client)
