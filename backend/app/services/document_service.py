"""Authorized document access: listing, detail, status, permissions, deletion, chunk previews."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.authz import Principal, chunk_filter_for, document_filter_for
from app.core.exceptions import NotFound
from app.db.models import AccessGroup, Document, DocumentChunk, DocumentGroupPermission
from app.schemas.rag import ChunkPreviewOut, DocumentOut
from app.services.ingestion_service import sync_chunk_permission_metadata
from app.services.storage import StorageBackend, get_storage


def _to_out(db: Session, doc: Document, *, with_groups: bool) -> DocumentOut:
    group_ids: list[uuid.UUID] = []
    group_names: list[str] = []
    if with_groups:  # group assignment is only disclosed to admins
        rows = db.execute(
            select(AccessGroup.id, AccessGroup.name)
            .join(DocumentGroupPermission, DocumentGroupPermission.group_id == AccessGroup.id)
            .where(DocumentGroupPermission.document_id == doc.id, AccessGroup.organization_id == doc.organization_id)
        ).all()
        group_ids = [r[0] for r in rows]
        group_names = [r[1] for r in rows]
    count = db.scalar(
        select(func.count())
        .select_from(DocumentChunk)
        .where(DocumentChunk.document_id == doc.id, DocumentChunk.organization_id == doc.organization_id)
    )
    return DocumentOut(
        id=doc.id,
        title=doc.title,
        original_filename=doc.original_filename,
        file_type=doc.file_type,
        status=doc.status,
        status_detail=doc.status_detail,
        visibility=doc.visibility,
        group_ids=group_ids,
        group_names=group_names,
        uploaded_by_user_id=doc.uploaded_by_user_id,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        chunk_count=count or 0,
    )


def list_documents(db: Session, p: Principal) -> list[DocumentOut]:
    # Admins additionally see not-yet-ready (pending/processing/failed) documents of their tenant.
    stmt = (
        select(Document).where(document_filter_for(p, include_unready=p.is_admin)).order_by(Document.created_at.desc())
    )
    return [_to_out(db, d, with_groups=p.is_admin) for d in db.scalars(stmt)]


def get_document(db: Session, p: Principal, document_id: uuid.UUID) -> Document:
    """Missing, other-tenant and not-permitted all yield the same 404 (no existence oracle)."""
    doc = db.scalar(
        select(Document).where(Document.id == document_id, document_filter_for(p, include_unready=p.is_admin))
    )
    if doc is None:
        raise NotFound("Document not found")
    return doc


def get_document_out(db: Session, p: Principal, document_id: uuid.UUID) -> DocumentOut:
    return _to_out(db, get_document(db, p, document_id), with_groups=p.is_admin)


def set_permissions(
    db: Session, p: Principal, document_id: uuid.UUID, group_ids: list[uuid.UUID], visibility: str
) -> Document:
    doc = get_document(db, p, document_id)
    valid = set(
        db.scalars(
            select(AccessGroup.id).where(
                AccessGroup.organization_id == p.organization_id, AccessGroup.id.in_(group_ids)
            )
        )
    )
    if valid != set(group_ids):
        raise NotFound("Group not found")
    db.query(DocumentGroupPermission).filter(DocumentGroupPermission.document_id == doc.id).delete()
    for gid in valid:
        db.add(DocumentGroupPermission(document_id=doc.id, group_id=gid, organization_id=p.organization_id))
    doc.visibility = visibility
    db.flush()
    sync_chunk_permission_metadata(db, doc)
    db.flush()
    return doc


def delete_document(
    db: Session, p: Principal, document_id: uuid.UUID, storage: StorageBackend | None = None
) -> uuid.UUID:
    doc = get_document(db, p, document_id)
    path = doc.storage_path
    doc_id = doc.id
    db.delete(doc)  # chunks + permissions cascade at the database level
    db.flush()
    (storage or get_storage()).delete(path)
    return doc_id


def document_status(db: Session, p: Principal, document_id: uuid.UUID) -> tuple[Document, int]:
    doc = get_document(db, p, document_id)
    count = db.scalar(
        select(func.count())
        .select_from(DocumentChunk)
        .where(DocumentChunk.document_id == doc.id, DocumentChunk.organization_id == p.organization_id)
    )
    return doc, count or 0


def get_chunk_preview(db: Session, p: Principal, chunk_id: uuid.UUID) -> ChunkPreviewOut:
    """Citation/source preview: passes through the same authorization filter as retrieval."""
    row = db.execute(
        select(DocumentChunk, Document.title)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(DocumentChunk.id == chunk_id, chunk_filter_for(p))
    ).first()
    if row is None:
        raise NotFound("Source not found")
    chunk, title = row
    return ChunkPreviewOut(
        chunk_id=chunk.id,
        document_id=chunk.document_id,
        document_title=title,
        page_number=chunk.page_number,
        section_title=chunk.section_title,
        text=chunk.text,
    )
