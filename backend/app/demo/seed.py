"""Idempotent demo seeding (Acme Corp + a second tenant). Shared by scripts, tests and evals."""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import DOC_STATUS_READY
from app.db.models import AccessGroup, Document, Organization, User, UserGroup
from app.db.session import set_tenant
from app.demo import data
from app.services import auth_service
from app.services.cache_service import CacheService
from app.services.embedding_service import EmbeddingService
from app.services.ingestion_service import create_document, ingest_document
from app.services.storage import StorageBackend


@dataclass
class SeedResult:
    org_id: uuid.UUID
    user_ids: dict[str, uuid.UUID] = field(default_factory=dict)
    group_ids: dict[str, uuid.UUID] = field(default_factory=dict)
    doc_ids: dict[str, uuid.UUID] = field(default_factory=dict)


def demo_password() -> str:
    pw = os.environ.get(data.DEMO_PASSWORD_ENV)
    if not pw:
        raise RuntimeError(
            f"Set {data.DEMO_PASSWORD_ENV} to a password (>=12 chars, mixed case + digit) for demo users"
        )
    return pw


def _org(db: Session, name: str, slug: str) -> Organization:
    org = db.scalar(select(Organization).where(Organization.slug == slug))
    if org is None:
        org = Organization(name=name, slug=slug)
        db.add(org)
        db.flush()
    return org


def seed_tenant(
    db: Session,
    *,
    name: str,
    slug: str,
    users: dict[str, tuple[str, list[str], list[str]]],
    docs: list[data.DemoDoc],
    password: str,
    embedder: EmbeddingService | None = None,
    storage: StorageBackend | None = None,
    group_names: list[str] | None = None,
) -> SeedResult:
    org = _org(db, name, slug)
    set_tenant(db, org.id)
    res = SeedResult(org_id=org.id)

    for gname in group_names or list(data.GROUPS):
        g = db.scalar(select(AccessGroup).where(AccessGroup.organization_id == org.id, AccessGroup.name == gname))
        if g is None:
            g = auth_service.create_group(db, org.id, gname, data.GROUPS.get(gname, ""))
        res.group_ids[gname] = g.id

    for email, (full_name, roles, groups) in users.items():
        u = db.scalar(select(User).where(User.email == email))
        if u is None:
            u = auth_service.create_user(
                db,
                organization_id=org.id,
                email=email,
                password=password,
                full_name=full_name,
                roles=roles,
            )
        res.user_ids[email] = u.id
        for gname in groups:
            if db.get(UserGroup, (u.id, res.group_ids[gname])) is None:
                db.add(UserGroup(user_id=u.id, group_id=res.group_ids[gname], organization_id=org.id))
    db.flush()

    admin_email = next(e for e, (_, roles, _) in users.items() if "admin" in roles)
    for d in docs:
        existing = db.scalar(select(Document).where(Document.organization_id == org.id, Document.title == d.title))
        if existing is not None:
            res.doc_ids[d.key] = existing.id
            continue
        doc = create_document(
            db,
            organization_id=org.id,
            user_id=res.user_ids[admin_email],
            filename=d.filename,
            content_type="text/markdown",
            data=d.as_markdown().encode("utf-8"),
            title=d.title,
            group_ids=[res.group_ids[g] for g in d.groups],
            visibility="restricted",
            storage=storage,
        )
        doc = ingest_document(db, doc.id, embedder=embedder, storage=storage)
        if doc.status != DOC_STATUS_READY:
            raise RuntimeError(f"seed ingestion failed for {d.title}: {doc.status_detail}")
        res.doc_ids[d.key] = doc.id
    db.flush()
    CacheService().bump_epoch(org.id)
    return res


def seed_demo(db: Session, *, password: str, embedder=None, storage=None) -> tuple[SeedResult, SeedResult]:
    acme = seed_tenant(
        db,
        name=data.ORG_NAME,
        slug=data.ORG_SLUG,
        users=data.USERS,
        docs=data.DOCS,
        password=password,
        embedder=embedder,
        storage=storage,
    )
    globex = seed_tenant(
        db,
        name=data.OTHER_ORG_NAME,
        slug=data.OTHER_ORG_SLUG,
        users=data.OTHER_USERS,
        docs=[data.OTHER_TENANT_DOC],
        password=password,
        embedder=embedder,
        storage=storage,
        group_names=["all-employees"],
    )
    return acme, globex
