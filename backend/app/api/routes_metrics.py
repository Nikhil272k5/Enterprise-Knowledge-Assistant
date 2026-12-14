from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db_session, require_admin
from app.core.authz import Principal
from app.schemas.rag import AuditLogOut
from app.services import audit_service, metrics_service

router = APIRouter(prefix="/api/v1", tags=["audit", "metrics"])


# ----------------------------------------------------------------------------- audit (admin)
@router.get("/audit/logs", response_model=list[AuditLogOut])
def audit_logs(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    event_type: str | None = Query(None, max_length=60),
    decision: str | None = Query(None, pattern="^(allowed|refused|blocked|error)$"),
    p: Principal = Depends(require_admin),
    db: Session = Depends(get_db_session),
):
    return audit_service.list_logs(db, p, limit=limit, offset=offset, event_type=event_type, decision=decision)


@router.get("/audit/logs/{audit_log_id}", response_model=AuditLogOut)
def audit_log(
    audit_log_id: uuid.UUID,
    p: Principal = Depends(require_admin),
    db: Session = Depends(get_db_session),
):
    return audit_service.get_log(db, p, audit_log_id)


# ----------------------------------------------------------------------------- metrics (admin)
def _filters(
    since: datetime | None = Query(None),
    until: datetime | None = Query(None),
    model: str | None = Query(None, max_length=100),
    prompt_version: str | None = Query(None, max_length=50),
    retrieval_config_version: str | None = Query(None, max_length=50),
) -> dict:
    return {
        "since": since,
        "until": until,
        "model": model,
        "prompt_version": prompt_version,
        "retrieval_config_version": retrieval_config_version,
    }


@router.get("/metrics/overview")
def overview(f: dict = Depends(_filters), p: Principal = Depends(require_admin), db: Session = Depends(get_db_session)):
    data = metrics_service.overview(db, p.organization_id, **f)
    data["available_filters"] = metrics_service.distinct_versions(db, p.organization_id)
    return data


@router.get("/metrics/latency")
def latency(f: dict = Depends(_filters), p: Principal = Depends(require_admin), db: Session = Depends(get_db_session)):
    d = metrics_service.compute(metrics_service._rows(db, p.organization_id, **f))
    return {k: d[k] for k in ("latency_ms", "retrieval_latency_ms", "rerank_latency_ms", "llm_latency_ms")}


@router.get("/metrics/cost")
def cost(f: dict = Depends(_filters), p: Principal = Depends(require_admin), db: Session = Depends(get_db_session)):
    d = metrics_service.compute(metrics_service._rows(db, p.organization_id, **f))
    return {
        k: d[k]
        for k in ("total_cost_usd", "cost_per_query_usd", "prompt_tokens", "completion_tokens", "total_questions")
    }


@router.get("/metrics/quality")
def quality(f: dict = Depends(_filters), p: Principal = Depends(require_admin), db: Session = Depends(get_db_session)):
    d = metrics_service.compute(metrics_service._rows(db, p.organization_id, **f))
    return {
        "refusal_rate": d["refusal_rate"],
        "error_rate": d["error_rate"],
        "successful_questions": d["successful_questions"],
        "evaluation": metrics_service.latest_eval(db, p.organization_id),
    }


@router.get("/metrics/cache")
def cache(f: dict = Depends(_filters), p: Principal = Depends(require_admin), db: Session = Depends(get_db_session)):
    d = metrics_service.compute(metrics_service._rows(db, p.organization_id, **f))
    return {
        "cache_hit_rate": d["cache_hit_rate"],
        "cache_hits": d["cache_hits"],
        "total_questions": d["total_questions"],
    }
