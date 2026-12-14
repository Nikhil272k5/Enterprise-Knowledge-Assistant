"""Ingestion worker. Same entry point is used by FastAPI BackgroundTasks and a standalone process.

`run_ingestion(document_id)` is a plain function with only JSON-serialisable arguments, so it can be
registered unchanged as a Celery/RQ task later. Run a poller with: python -m app.workers.ingestion_worker
"""

from __future__ import annotations

import logging
import time
import uuid

from sqlalchemy import select

from app.core.constants import DOC_STATUS_PENDING
from app.core.logging import configure_logging, log_event
from app.db.models import Document
from app.db.session import session_scope, set_tenant
from app.services.cache_service import CacheService
from app.services.ingestion_service import ingest_document

logger = logging.getLogger(__name__)


def run_ingestion(document_id: str, organization_id: str) -> None:
    with session_scope() as db:
        set_tenant(db, uuid.UUID(organization_id))
        doc = ingest_document(db, uuid.UUID(document_id))
        status = doc.status
    CacheService().bump_epoch(uuid.UUID(organization_id))  # new content => stale answers invalid
    log_event(logger, "ingestion_finished", document_id=document_id, status=status)


def poll_forever(interval: float = 3.0) -> None:  # pragma: no cover - long-running loop
    """Picks up `pending` documents (the DB is the queue). One tenant context per document."""
    configure_logging()
    log_event(logger, "worker_started")
    while True:
        with session_scope() as db:
            # RLS hides rows without a tenant: list tenants first via the organizations table.
            from app.db.models import Organization

            org_ids = [o for o in db.scalars(select(Organization.id))]
        for org_id in org_ids:
            with session_scope() as db:
                set_tenant(db, org_id)
                pending = list(db.scalars(select(Document.id).where(Document.status == DOC_STATUS_PENDING)))
            for doc_id in pending:
                run_ingestion(str(doc_id), str(org_id))
        time.sleep(interval)


if __name__ == "__main__":  # pragma: no cover
    poll_forever()
