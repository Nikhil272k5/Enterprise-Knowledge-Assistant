from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db_session, require_admin
from app.core.authz import Principal
from app.core.exceptions import NotFound
from app.db.models import Organization
from app.schemas.auth import (
    AssignGroupsRequest,
    AssignRolesRequest,
    CreateUserRequest,
    GroupCreate,
    GroupOut,
)
from app.services import audit_service, auth_service
from app.services.cache_service import CacheService

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get("/organization")
def organization(p: Principal = Depends(require_admin), db: Session = Depends(get_db_session)):
    org = db.get(Organization, p.organization_id)
    if org is None:
        raise NotFound("Organization not found")
    users = auth_service.list_users(db, p.organization_id)
    return {
        "id": org.id,
        "name": org.name,
        "slug": org.slug,
        "created_at": org.created_at,
        "users": [
            {
                "id": u.user_id,
                "email": u.email,
                "full_name": u.full_name,
                "roles": sorted(u.role_names),
                "groups": sorted(u.group_names),
                "group_ids": sorted(str(g) for g in u.group_ids),
            }
            for u in users
        ],
    }


@router.post("/groups", response_model=GroupOut, status_code=201)
def create_group(body: GroupCreate, p: Principal = Depends(require_admin), db: Session = Depends(get_db_session)):
    g = auth_service.create_group(db, p.organization_id, body.name, body.description)
    audit_service.record(
        db,
        organization_id=p.organization_id,
        user_id=p.user_id,
        event_type="group_created",
        decision="allowed",
        metadata={"group_id": str(g.id)},
    )
    return GroupOut(id=g.id, name=g.name, description=g.description)


@router.get("/groups", response_model=list[GroupOut])
def list_groups(p: Principal = Depends(require_admin), db: Session = Depends(get_db_session)):
    return [
        GroupOut(id=g.id, name=g.name, description=g.description)
        for g in auth_service.list_groups(db, p.organization_id)
    ]


@router.post("/users", status_code=201)
def create_user(
    body: CreateUserRequest,
    p: Principal = Depends(require_admin),
    db: Session = Depends(get_db_session),
):
    user = auth_service.create_user(
        db,
        organization_id=p.organization_id,
        email=body.email,
        password=body.password,
        full_name=body.full_name,
        roles=body.roles,
    )
    if body.group_ids:
        auth_service.set_user_groups(db, p.organization_id, user.id, body.group_ids)
    audit_service.record(
        db,
        organization_id=p.organization_id,
        user_id=p.user_id,
        event_type="user_created",
        decision="allowed",
        metadata={"target_user_id": str(user.id)},
    )
    return {"id": user.id, "email": user.email}


@router.post("/users/{user_id}/groups")
def assign_groups(
    user_id: uuid.UUID,
    body: AssignGroupsRequest,
    p: Principal = Depends(require_admin),
    db: Session = Depends(get_db_session),
):
    auth_service.set_user_groups(db, p.organization_id, user_id, body.group_ids)
    CacheService().bump_epoch(p.organization_id)
    audit_service.record(
        db,
        organization_id=p.organization_id,
        user_id=p.user_id,
        event_type="user_groups_changed",
        decision="allowed",
        metadata={"target_user_id": str(user_id), "group_ids": [str(g) for g in body.group_ids]},
    )
    return {"user_id": user_id, "group_ids": body.group_ids}


@router.post("/users/{user_id}/roles")
def assign_roles(
    user_id: uuid.UUID,
    body: AssignRolesRequest,
    p: Principal = Depends(require_admin),
    db: Session = Depends(get_db_session),
):
    auth_service.set_user_roles(db, p.organization_id, user_id, body.roles, acting_user_id=p.user_id)
    CacheService().bump_epoch(p.organization_id)
    audit_service.record(
        db,
        organization_id=p.organization_id,
        user_id=p.user_id,
        event_type="user_roles_changed",
        decision="allowed",
        metadata={"target_user_id": str(user_id), "roles": body.roles},
    )
    return {"user_id": user_id, "roles": body.roles}
