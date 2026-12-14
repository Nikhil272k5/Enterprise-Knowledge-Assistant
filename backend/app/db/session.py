"""Database engine/session management (PostgreSQL + pgvector required)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def build_engine(url: str) -> Engine:
    if not url.startswith("postgresql"):
        raise RuntimeError("DATABASE_URL must be a PostgreSQL URL (pgvector is required)")
    return create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=10, future=True)


def get_engine() -> Engine:
    global _engine, _factory
    if _engine is None:
        _engine = build_engine(get_settings().database_url)
        _factory = sessionmaker(bind=_engine, expire_on_commit=False, autoflush=False)
    return _engine


def set_engine(engine: Engine) -> None:
    """Used by tests / scripts to inject an engine."""
    global _engine, _factory
    _engine = engine
    _factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def get_session_factory() -> sessionmaker[Session]:
    get_engine()
    assert _factory is not None
    return _factory


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one transaction per request."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@event.listens_for(Session, "after_begin")
def _apply_tenant_context(session: Session, transaction, connection) -> None:  # noqa: ANN001
    """Re-apply the RLS tenant setting at the start of every transaction (transaction-local)."""
    org_id = session.info.get("org_id")
    if org_id:
        connection.execute(text("SELECT set_config('app.current_org', :org, true)"), {"org": str(org_id)})


def set_tenant(session: Session, organization_id: uuid.UUID) -> None:
    """Bind this session to a tenant for PostgreSQL Row Level Security (defense in depth)."""
    session.info["org_id"] = str(organization_id)
    session.execute(text("SELECT set_config('app.current_org', :org, true)"), {"org": str(organization_id)})


@contextmanager
def session_scope() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
