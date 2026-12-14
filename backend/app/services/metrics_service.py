"""Aggregated metrics over `query_metrics` (tenant-scoped) + alert-ready threshold checks."""

from __future__ import annotations

import math
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import EvaluationRun, QueryMetric


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile (0 for empty input)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return round(ordered[rank - 1], 2)


def _rows(
    db: Session,
    organization_id: uuid.UUID,
    *,
    since: datetime | None,
    until: datetime | None,
    model: str | None,
    prompt_version: str | None,
    retrieval_config_version: str | None,
) -> list[QueryMetric]:
    stmt = select(QueryMetric).where(QueryMetric.organization_id == organization_id)
    if since:
        stmt = stmt.where(QueryMetric.created_at >= since)
    if until:
        stmt = stmt.where(QueryMetric.created_at <= until)
    if model:
        stmt = stmt.where(QueryMetric.model == model)
    if prompt_version:
        stmt = stmt.where(QueryMetric.prompt_version == prompt_version)
    if retrieval_config_version:
        stmt = stmt.where(QueryMetric.retrieval_config_version == retrieval_config_version)
    return list(db.scalars(stmt))


def _avg(vals: list[float]) -> float:
    return round(sum(vals) / len(vals), 2) if vals else 0.0


def latest_eval(db: Session, organization_id: uuid.UUID) -> dict[str, Any] | None:
    """Latest completed run for THIS tenant (or a global CI run with no tenant); never another org."""
    run = db.scalar(
        select(EvaluationRun)
        .where(
            EvaluationRun.status == "completed",
            (EvaluationRun.organization_id == organization_id) | (EvaluationRun.organization_id.is_(None)),
        )
        .order_by(EvaluationRun.started_at.desc())
        .limit(1)
    )
    return run.metrics if run else None


def compute(rows: list[QueryMetric]) -> dict[str, Any]:
    total = len(rows)
    errors = [r for r in rows if r.error_type]
    refusals = [r for r in rows if r.refusal and not r.error_type]
    hits = [r for r in rows if r.cache_hit]
    lat = [r.total_latency_ms for r in rows]
    total_cost = round(sum(r.estimated_cost_usd for r in rows), 6)
    return {
        "total_questions": total,
        "successful_questions": total - len(errors),
        "refusal_rate": round(len(refusals) / total, 4) if total else 0.0,
        "error_rate": round(len(errors) / total, 4) if total else 0.0,
        "latency_ms": {
            "p50": percentile(lat, 50),
            "p95": percentile(lat, 95),
            "p99": percentile(lat, 99),
            "avg": _avg(lat),
        },
        "retrieval_latency_ms": {
            "p50": percentile([r.retrieval_latency_ms for r in rows], 50),
            "p95": percentile([r.retrieval_latency_ms for r in rows], 95),
        },
        "rerank_latency_ms": {"p95": percentile([r.rerank_latency_ms for r in rows], 95)},
        "llm_latency_ms": {
            "p50": percentile([r.llm_latency_ms for r in rows], 50),
            "p95": percentile([r.llm_latency_ms for r in rows], 95),
        },
        "cache_hit_rate": round(len(hits) / total, 4) if total else 0.0,
        "cache_hits": len(hits),
        "total_cost_usd": total_cost,
        "cost_per_query_usd": round(total_cost / total, 8) if total else 0.0,
        "prompt_tokens": sum(r.prompt_tokens for r in rows),
        "completion_tokens": sum(r.completion_tokens for r in rows),
    }


def alerts(stats: dict[str, Any], eval_metrics: dict[str, Any] | None) -> list[dict[str, Any]]:
    s = get_settings()
    checks = [
        ("p95_latency", stats["latency_ms"]["p95"], s.alert_p95_latency_ms, "gt"),
        ("error_rate", stats["error_rate"], s.alert_error_rate, "gt"),
        ("cost_per_query", stats["cost_per_query_usd"], s.alert_cost_per_query_usd, "gt"),
    ]
    if eval_metrics and "overall_score" in eval_metrics:
        checks.append(("evaluation_score", eval_metrics["overall_score"], s.alert_min_eval_score, "lt"))
    out = []
    for name, value, threshold, op in checks:
        firing = value > threshold if op == "gt" else value < threshold
        out.append({"name": name, "value": value, "threshold": threshold, "firing": firing})
    return out


def overview(db: Session, organization_id: uuid.UUID, **filters: Any) -> dict[str, Any]:
    stats = compute(_rows(db, organization_id, **filters))
    ev = latest_eval(db, organization_id)
    stats["evaluation"] = ev
    stats["alerts"] = alerts(stats, ev)
    return stats


def distinct_versions(db: Session, organization_id: uuid.UUID) -> dict[str, list[str]]:
    rows = _rows(
        db, organization_id, since=None, until=None, model=None, prompt_version=None, retrieval_config_version=None
    )
    return {
        "models": sorted({r.model for r in rows if r.model}),
        "prompt_versions": sorted({r.prompt_version for r in rows if r.prompt_version}),
        "retrieval_config_versions": sorted({r.retrieval_config_version for r in rows if r.retrieval_config_version}),
    }
