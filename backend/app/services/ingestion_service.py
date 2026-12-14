"""Upload validation, text extraction, chunk/embed/index pipeline (idempotent via checksum)."""

from __future__ import annotations

import hashlib
import io
import logging
import re
import uuid
from datetime import UTC, datetime
from pathlib import PurePath

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.constants import (
    DOC_STATUS_FAILED,
    DOC_STATUS_PENDING,
    DOC_STATUS_PROCESSING,
    DOC_STATUS_READY,
)
from app.core.exceptions import ConflictError, PayloadTooLarge, UnsupportedMedia
from app.core.logging import log_event
from app.db.models import Document, DocumentChunk, DocumentGroupPermission
from app.services.chunking_service import Page, chunk_pages
from app.services.embedding_service import EmbeddingService
from app.services.storage import StorageBackend, get_storage

logger = logging.getLogger(__name__)

ALLOWED: dict[str, tuple[str, set[str]]] = {
    ".pdf": ("pdf", {"application/pdf"}),
    ".docx": (
        "docx",
        {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    ),
    ".txt": ("txt", {"text/plain"}),
    ".md": ("md", {"text/markdown", "text/x-markdown", "text/plain"}),
    ".markdown": ("md", {"text/markdown", "text/x-markdown", "text/plain"}),
}
_GENERIC_MIME = {"application/octet-stream", ""}


def sanitize_filename(name: str) -> str:
    base = PurePath(name.replace("\\", "/")).name
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .")
    return base[:200] or "document"


def validate_upload(filename: str, content_type: str | None, data: bytes) -> tuple[str, str]:
    """-> (file_type, ext). Checks size, extension allow-list, declared MIME and magic bytes."""
    s = get_settings()
    if not data:
        raise UnsupportedMedia("Empty file")
    if len(data) > s.max_upload_bytes:
        raise PayloadTooLarge(f"File exceeds the {s.max_upload_mb} MB limit")
    ext = PurePath(filename).suffix.lower()
    if ext not in ALLOWED:
        raise UnsupportedMedia("Unsupported file type. Allowed: PDF, DOCX, TXT, Markdown")
    file_type, mimes = ALLOWED[ext]
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct not in mimes and ct not in _GENERIC_MIME:
        raise UnsupportedMedia("File content type does not match its extension")
    if file_type == "pdf" and not data.startswith(b"%PDF-"):
        raise UnsupportedMedia("File is not a valid PDF")
    if file_type == "docx" and not data.startswith(b"PK\x03\x04"):
        raise UnsupportedMedia("File is not a valid DOCX")
    if file_type in {"txt", "md"}:
        if b"\x00" in data[:4096]:
            raise UnsupportedMedia("File is not a text file")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise UnsupportedMedia("Text files must be UTF-8 encoded") from exc
    return file_type, ext


# --------------------------------------------------------------------------- extraction
def extract_pages(file_type: str, data: bytes) -> list[Page]:
    if file_type == "pdf":
        import fitz  # PyMuPDF

        pages: list[Page] = []
        with fitz.open(stream=data, filetype="pdf") as pdf:
            for i, page in enumerate(pdf, start=1):
                text = page.get_text("text")
                if text.strip():
                    pages.append(Page(text=text, number=i))
        return pages
    if file_type == "docx":
        import docx

        document = docx.Document(io.BytesIO(data))
        lines: list[str] = []
        for para in document.paragraphs:
            if not para.text.strip():
                lines.append("")
                continue
            style = (para.style.name or "") if para.style is not None else ""
            m = re.match(r"Heading (\d)", style)
            lines.append(f"{'#' * int(m.group(1))} {para.text}" if m else para.text)
        for table in document.tables:
            for row in table.rows:
                lines.append(" | ".join(c.text.strip() for c in row.cells))
        return [Page(text="\n".join(lines), number=None)]
    return [Page(text=data.decode("utf-8"), number=None)]


# --------------------------------------------------------------------------- lifecycle
def create_document(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    filename: str,
    content_type: str | None,
    data: bytes,
    title: str | None,
    group_ids: list[uuid.UUID],
    visibility: str,
    storage: StorageBackend | None = None,
) -> Document:
    """Validate + persist the file and a `pending` Document row (idempotent per tenant+checksum)."""
    safe_name = sanitize_filename(filename)
    file_type, ext = validate_upload(safe_name, content_type, data)
    checksum = hashlib.sha256(data).hexdigest()
    existing = db.scalar(
        select(Document).where(Document.organization_id == organization_id, Document.checksum == checksum)
    )
    if existing is not None:
        raise ConflictError("This document has already been uploaded")  # idempotent re-upload
    doc_id = uuid.uuid4()
    path = (storage or get_storage()).save(organization_id, doc_id, ext, data)
    doc = Document(
        id=doc_id,
        organization_id=organization_id,
        title=(title or PurePath(safe_name).stem.replace("_", " ")).strip()[:300],
        original_filename=safe_name,
        file_type=file_type,
        storage_path=path,
        checksum=checksum,
        uploaded_by_user_id=user_id,
        visibility=visibility,
        status=DOC_STATUS_PENDING,
    )
    db.add(doc)
    db.flush()
    for gid in dict.fromkeys(group_ids):
        db.add(DocumentGroupPermission(document_id=doc.id, group_id=gid, organization_id=organization_id))
    db.flush()
    return doc


def ingest_document(
    db: Session,
    document_id: uuid.UUID,
    *,
    embedder: EmbeddingService | None = None,
    storage: StorageBackend | None = None,
) -> Document:
    """Extract -> chunk -> embed -> store. Safe to re-run: existing chunks are replaced atomically."""
    s = get_settings()
    doc = db.get(Document, document_id)
    if doc is None:
        raise ValueError("document not found")
    embedder = embedder or EmbeddingService()
    doc.status = DOC_STATUS_PROCESSING
    doc.status_detail = None
    db.flush()
    try:
        data = (storage or get_storage()).read(doc.storage_path)
        pages = extract_pages(doc.file_type, data)
        chunks = chunk_pages(pages)
        if not chunks:
            raise ValueError("No extractable text found in the document")
        vectors = embedder.embed_texts([c.text for c in chunks])
        group_ids = [
            str(g)
            for g in db.scalars(
                select(DocumentGroupPermission.group_id).where(DocumentGroupPermission.document_id == doc.id)
            )
        ]
        db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
        uploaded_at = (doc.created_at or datetime.now(UTC)).isoformat()
        for c, vec in zip(chunks, vectors, strict=True):
            db.add(
                DocumentChunk(
                    organization_id=doc.organization_id,
                    document_id=doc.id,
                    chunk_index=c.chunk_index,
                    text=c.text,
                    page_number=c.page_number,
                    section_title=c.section_title,
                    token_count=c.token_count,
                    embedding=vec,
                    meta={
                        "organization_id": str(doc.organization_id),
                        "document_id": str(doc.id),
                        "title": doc.title,
                        "filename": doc.original_filename,
                        "page_number": c.page_number,
                        "section_title": c.section_title,
                        "allowed_group_ids": group_ids,
                        "uploaded_at": uploaded_at,
                        "embedding_model": embedder.model_name,
                        "chunking_config_version": s.chunking_config_version,
                    },
                )
            )
        doc.status = DOC_STATUS_READY
        doc.status_detail = None
    except Exception as exc:
        db.rollback()
        doc = db.get(Document, document_id)
        assert doc is not None
        doc.status = DOC_STATUS_FAILED
        # Short, non-sensitive reason only; full detail stays in server logs.
        doc.status_detail = "Ingestion failed: " + (
            str(exc)[:120] if isinstance(exc, ValueError) else "could not process this file"
        )
        log_event(
            logger, "ingestion_failed", level=logging.ERROR, document_id=str(document_id), error_type=type(exc).__name__
        )
    db.flush()
    return doc


def sync_chunk_permission_metadata(db: Session, doc: Document) -> None:
    """Keep the denormalised `allowed_group_ids` chunk metadata in step with the ACL table."""
    group_ids = [
        str(g)
        for g in db.scalars(
            select(DocumentGroupPermission.group_id).where(DocumentGroupPermission.document_id == doc.id)
        )
    ]
    for chunk in db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc.id)):
        chunk.meta = {**chunk.meta, "allowed_group_ids": group_ids}
