from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.core.kv import get_store

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    """Liveness: the process is up (no dependency checks)."""
    return {"status": "ok"}


@router.get("/ready")
def ready(db: Session = Depends(get_db_session)):
    """Readiness: PostgreSQL (with pgvector) and Redis are reachable. No details are exposed."""
    checks = {"database": False, "pgvector": False, "cache": False}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = True
        checks["pgvector"] = bool(db.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")))
    except Exception:  # noqa: BLE001
        db.rollback()
    checks["cache"] = get_store().ping()
    ok = all(checks.values())
    return JSONResponse(
        status_code=200 if ok else 503, content={"status": "ready" if ok else "not_ready", "checks": checks}
    )
