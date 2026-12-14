from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_db_session, get_principal, require_admin, upload_rate_limit
from app.core.authz import Principal
from app.core.config import get_settings
from app.core.constants import DECISION_ALLOWED
from app.core.exceptions import AppError, NotFound, PayloadTooLarge
from app.schemas.rag import (
    ChunkPreviewOut,
    DocumentOut,
    DocumentStatusOut,
    PermissionsRequest,
)
from app.services import audit_service, document_service, ingestion_service
from app.services.cache_service import CacheService
from app.workers.ingestion_worker import run_ingestion

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


def _parse_group_ids(raw: str) -> list[uuid.UUID]:
    try:
        return [uuid.UUID(x.strip()) for x in raw.split(",") if x.strip()]
    except ValueError as exc:
        raise AppError("group_ids must be a comma-separated list of UUIDs") from exc


@router.post("/upload", response_model=DocumentOut, status_code=202)
async def upload(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    title: str | None = Form(default=None, max_length=300),
    group_ids: str = Form(default=""),
    visibility: str = Form(default="restricted"),
    p: Principal = Depends(upload_rate_limit),
    db: Session = Depends(get_db_session),
) -> DocumentOut:
    """Admin only. Files are validated, stored, then ingested asynchronously."""
    s = get_settings()
    if visibility not in {"restricted", "public"}:
        raise AppError("visibility must be 'restricted' or 'public'")
    # Read at most limit+1 bytes so an oversized upload can never exhaust memory.
    data = await file.read(s.max_upload_bytes + 1)
    if len(data) > s.max_upload_bytes:
        raise PayloadTooLarge(f"File exceeds the {s.max_upload_mb} MB limit")
    gids = _parse_group_ids(group_ids)
    from app.services.auth_service import list_groups

    valid = {g.id for g in list_groups(db, p.organization_id)}
    if not set(gids) <= valid:
        raise NotFound("Group not found")
    doc = ingestion_service.create_document(
        db,
        organization_id=p.organization_id,
        user_id=p.user_id,
        filename=file.filename or "document",
        content_type=file.content_type,
        data=data,
        title=title,
        group_ids=gids,
        visibility=visibility,
    )
    audit_service.record(
        db,
        organization_id=p.organization_id,
        user_id=p.user_id,
        event_type="document_uploaded",
        decision=DECISION_ALLOWED,
        document_ids=[str(doc.id)],
        access_groups_used=[str(g) for g in gids],
        metadata={"visibility": visibility, "file_type": doc.file_type},
    )
    out = document_service.get_document_out(db, p, doc.id)
    db.commit()  # the worker runs in its own session, so the row must be visible first
    if s.ingestion_mode == "background":
        background.add_task(run_ingestion, str(doc.id), str(p.organization_id))
    return out


@router.get("", response_model=list[DocumentOut])
def list_documents(p: Principal = Depends(get_principal), db: Session = Depends(get_db_session)):
    return document_service.list_documents(db, p)


@router.get("/chunks/{chunk_id}", response_model=ChunkPreviewOut)
def chunk_preview(chunk_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db_session)):
    """Source preview for a citation. Same authorization filter as retrieval; 404 otherwise."""
    return document_service.get_chunk_preview(db, p, chunk_id)


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: uuid.UUID,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db_session),
):
    return document_service.get_document_out(db, p, document_id)


@router.get("/{document_id}/status", response_model=DocumentStatusOut)
def get_status(
    document_id: uuid.UUID,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db_session),
):
    doc, count = document_service.document_status(db, p, document_id)
    return DocumentStatusOut(id=doc.id, status=doc.status, status_detail=doc.status_detail, chunk_count=count)


@router.post("/{document_id}/permissions", response_model=DocumentOut)
def set_permissions(
    document_id: uuid.UUID,
    body: PermissionsRequest,
    p: Principal = Depends(require_admin),
    db: Session = Depends(get_db_session),
):
    document_service.set_permissions(db, p, document_id, body.group_ids, body.visibility)
    CacheService().bump_epoch(p.organization_id)  # drop cached answers built on old permissions
    audit_service.record(
        db,
        organization_id=p.organization_id,
        user_id=p.user_id,
        event_type="document_permissions_changed",
        decision=DECISION_ALLOWED,
        document_ids=[str(document_id)],
        access_groups_used=[str(g) for g in body.group_ids],
        metadata={"visibility": body.visibility},
    )
    return document_service.get_document_out(db, p, document_id)


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: uuid.UUID,
    p: Principal = Depends(require_admin),
    db: Session = Depends(get_db_session),
) -> None:
    document_service.delete_document(db, p, document_id)
    CacheService().bump_epoch(p.organization_id)
    audit_service.record(
        db,
        organization_id=p.organization_id,
        user_id=p.user_id,
        event_type="document_deleted",
        decision=DECISION_ALLOWED,
        document_ids=[str(document_id)],
    )
