from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db_session, require_admin
from app.core.authz import Principal
from app.core.exceptions import NotFound
from app.db.models import EvaluationRun
from app.schemas.rag import EvaluationRunOut, EvaluationRunRequest
from app.services import audit_service, evaluation_service

router = APIRouter(prefix="/api/v1/evaluations", tags=["evaluation"])


def _out(r: EvaluationRun, *, details: bool = False) -> EvaluationRunOut:
    metrics = dict(r.metrics or {})
    if not details:
        metrics.pop("details", None)
    return EvaluationRunOut(
        id=r.id,
        git_sha=r.git_sha,
        config=r.config,
        metrics=metrics,
        started_at=r.started_at,
        finished_at=r.finished_at,
        status=r.status,
    )


@router.post("/run", response_model=EvaluationRunOut, status_code=201)
def run(
    body: EvaluationRunRequest,
    p: Principal = Depends(require_admin),
    db: Session = Depends(get_db_session),
):
    """Runs the golden dataset through the live pipeline (deterministic fallback scoring)."""
    result = evaluation_service.run_evaluation(db, organization_id=p.organization_id)
    run_row = db.get(EvaluationRun, uuid.UUID(result["run_id"]))
    audit_service.record(
        db,
        organization_id=p.organization_id,
        user_id=p.user_id,
        event_type="evaluation_run",
        decision="allowed",
        metadata={"run_id": result["run_id"]},
    )
    return _out(run_row)  # type: ignore[arg-type]


@router.get("/runs", response_model=list[EvaluationRunOut])
def runs(p: Principal = Depends(require_admin), db: Session = Depends(get_db_session)):
    rows = db.scalars(
        select(EvaluationRun)
        .where((EvaluationRun.organization_id == p.organization_id) | (EvaluationRun.organization_id.is_(None)))
        .order_by(EvaluationRun.started_at.desc())
        .limit(50)
    )
    return [_out(r) for r in rows]


@router.get("/runs/{run_id}", response_model=EvaluationRunOut)
def run_detail(run_id: uuid.UUID, p: Principal = Depends(require_admin), db: Session = Depends(get_db_session)):
    r = db.scalar(
        select(EvaluationRun).where(
            EvaluationRun.id == run_id,
            (EvaluationRun.organization_id == p.organization_id) | (EvaluationRun.organization_id.is_(None)),
        )
    )
    if r is None:
        raise NotFound("Evaluation run not found")
    return _out(r, details=True)
