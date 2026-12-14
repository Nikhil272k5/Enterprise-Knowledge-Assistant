"""Authenticated principal + the single reusable retrieval-time authorization filter."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import and_, exists, false, or_
from sqlalchemy.orm import aliased
from sqlalchemy.sql.elements import ColumnElement

from app.core.constants import ADMIN_ROLE_ID, DOC_STATUS_READY
from app.core.logging import short_hash
from app.db.models import Document, DocumentChunk, DocumentGroupPermission


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    organization_id: uuid.UUID
    email: str
    full_name: str
    role_ids: frozenset[int] = field(default_factory=frozenset)
    role_names: frozenset[str] = field(default_factory=frozenset)
    group_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)
    group_names: frozenset[str] = field(default_factory=frozenset)

    @property
    def is_admin(self) -> bool:
        return ADMIN_ROLE_ID in self.role_ids

    @property
    def permission_hash(self) -> str:
        """Stable hash of everything that influences what this user may read (cache keys)."""
        basis = "|".join(
            [
                str(self.organization_id),
                "admin" if self.is_admin else "user",
                ",".join(sorted(str(g) for g in self.group_ids)),
            ]
        )
        return short_hash(basis)

    @property
    def groups_hash(self) -> str:
        return short_hash(",".join(sorted(str(g) for g in self.group_ids)))


def _group_match(
    organization_id: uuid.UUID,
    user_group_ids: Collection[uuid.UUID],
    doc: Any,
) -> ColumnElement[bool]:
    if not user_group_ids:
        return false()
    perm = aliased(DocumentGroupPermission)
    return (
        exists()
        .where(
            perm.document_id == doc.id,
            perm.organization_id == organization_id,
            perm.group_id.in_(list(user_group_ids)),
        )
        .correlate(doc)
    )


def _doc_clause(
    organization_id: uuid.UUID,
    user_role_ids: Collection[int],
    user_group_ids: Collection[uuid.UUID],
    doc: Any,
    *,
    include_unready: bool,
) -> ColumnElement[bool]:
    clauses: list[ColumnElement[bool]] = [doc.organization_id == organization_id]
    if not include_unready:
        clauses.append(doc.status == DOC_STATUS_READY)
    if ADMIN_ROLE_ID not in user_role_ids:
        clauses.append(or_(doc.visibility == "public", _group_match(organization_id, user_group_ids, doc)))
    return and_(*clauses)


def get_authorized_chunk_filters(
    organization_id: uuid.UUID,
    user_id: uuid.UUID,  # noqa: ARG001  (part of the contract; reserved for per-user ACLs)
    user_role_ids: Collection[int],
    user_group_ids: Collection[uuid.UUID],
) -> ColumnElement[bool]:
    """Boolean SQL expression over `DocumentChunk` that is TRUE only for chunks the user may read.

    A chunk is readable iff
      1. chunk.organization_id == the user's organization, AND
      2. its (ready) document is public to the tenant, OR assigned to >=1 of the user's groups,
         OR the user holds the organization admin role.

    The expression is composed into the *database query* of every retrieval path (vector,
    keyword, citation fetch, previews) so unauthorized rows are never fetched. It fails closed:
    a document is public only when its visibility is explicitly 'public'.
    """
    doc = aliased(Document)
    visible = (
        exists()
        .where(
            doc.id == DocumentChunk.document_id,
            _doc_clause(organization_id, user_role_ids, user_group_ids, doc, include_unready=False),
        )
        .correlate(DocumentChunk)
    )
    return and_(DocumentChunk.organization_id == organization_id, visible)


def get_authorized_document_filters(
    organization_id: uuid.UUID,
    user_id: uuid.UUID,  # noqa: ARG001
    user_role_ids: Collection[int],
    user_group_ids: Collection[uuid.UUID],
    *,
    include_unready: bool = False,
) -> ColumnElement[bool]:
    """Same rules expressed over `Document` rows (listings, status, previews)."""
    return _doc_clause(organization_id, user_role_ids, user_group_ids, Document, include_unready=include_unready)


def chunk_filter_for(p: Principal) -> ColumnElement[bool]:
    return get_authorized_chunk_filters(p.organization_id, p.user_id, p.role_ids, p.group_ids)


def document_filter_for(p: Principal, *, include_unready: bool = False) -> ColumnElement[bool]:
    return get_authorized_document_filters(
        p.organization_id, p.user_id, p.role_ids, p.group_ids, include_unready=include_unready
    )


def authorization_reason(principal: Principal, visibility: str) -> str:
    if principal.is_admin:
        return "organization_admin"
    return "public_to_tenant" if visibility == "public" else "group_membership"
