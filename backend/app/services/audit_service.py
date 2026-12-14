"""Audit trail. Records ids and hashes - never document text or raw secrets."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.authz import Principal
from app.core.exceptions import NotFound
from app.db.models import AuditLog
from app.schemas.rag import AuditLogOut

logger = logging.getLogger(__name__)
MAX_QUERY_CHARS = 500


def record(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID | None,
    event_type: str,
    decision: str,
    query_text: str | None = None,
    document_ids: list[str] | None = None,
    chunk_ids: list[str] | None = None,
    access_groups_used: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        organization_id=organization_id,
        user_id=user_id,
        event_type=event_type,
        decision=decision,
        query_text=query_text[:MAX_QUERY_CHARS] if query_text else None,
        document_ids=document_ids or [],
        chunk_ids=chunk_ids or [],
        access_groups_used=access_groups_used or [],
        meta=metadata or {},
    )
    db.add(entry)
    db.flush()
    return entry


def _out(a: AuditLog) -> AuditLogOut:
    return AuditLogOut(
        id=a.id,
        user_id=a.user_id,
        event_type=a.event_type,
        query_text=a.query_text,
        document_ids=a.document_ids,
        chunk_ids=a.chunk_ids,
        access_groups_used=a.access_groups_used,
        decision=a.decision,
        metadata=a.meta,
        created_at=a.created_at,
    )


def list_logs(
    db: Session,
    p: Principal,
    *,
    limit: int = 100,
    offset: int = 0,
    event_type: str | None = None,
    decision: str | None = None,
) -> list[AuditLogOut]:
    stmt = select(AuditLog).where(AuditLog.organization_id == p.organization_id)  # tenant filter
    if event_type:
        stmt = stmt.where(AuditLog.event_type == event_type)
    if decision:
        stmt = stmt.where(AuditLog.decision == decision)
    stmt = stmt.order_by(AuditLog.created_at.desc()).limit(min(limit, 500)).offset(offset)
    return [_out(a) for a in db.scalars(stmt)]


def get_log(db: Session, p: Principal, log_id: uuid.UUID) -> AuditLogOut:
    a = db.scalar(select(AuditLog).where(AuditLog.id == log_id, AuditLog.organization_id == p.organization_id))
    if a is None:
        raise NotFound("Audit log not found")
    return _out(a)
