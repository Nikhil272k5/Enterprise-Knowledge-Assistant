"""Registration, login, token refresh, principal loading and admin user/group management."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.authz import Principal
from app.core.config import get_settings
from app.core.constants import ROLE_ID_BY_NAME
from app.core.exceptions import (
    AppError,
    AuthenticationError,
    ConflictError,
    NotFound,
)
from app.core.logging import log_event
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    hash_refresh_token,
    new_refresh_token,
    verify_password,
)
from app.db.models import (
    AccessGroup,
    Organization,
    RefreshToken,
    Role,
    User,
    UserGroup,
    UserRole,
)
from app.schemas.auth import TokenResponse, slugify

logger = logging.getLogger(__name__)
DEFAULT_GROUP = "all-employees"


def _roles_of(db: Session, user_id: uuid.UUID) -> tuple[frozenset[int], frozenset[str]]:
    rows = db.execute(
        select(Role.id, Role.name).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user_id)
    ).all()
    return frozenset(r[0] for r in rows), frozenset(r[1] for r in rows)


def load_principal(db: Session, user: User) -> Principal:
    """Always re-reads roles and groups from the database (JWT claims are never trusted)."""
    role_ids, role_names = _roles_of(db, user.id)
    groups = db.execute(
        select(AccessGroup.id, AccessGroup.name)
        .join(UserGroup, UserGroup.group_id == AccessGroup.id)
        .where(
            UserGroup.user_id == user.id,
            UserGroup.organization_id == user.organization_id,
            AccessGroup.organization_id == user.organization_id,
        )
    ).all()
    return Principal(
        user_id=user.id,
        organization_id=user.organization_id,
        email=user.email,
        full_name=user.full_name,
        role_ids=role_ids,
        role_names=role_names,
        group_ids=frozenset(g[0] for g in groups),
        group_names=frozenset(g[1] for g in groups),
    )


def principal_from_token(db: Session, token: str) -> Principal:
    payload = decode_access_token(token)
    try:
        user_id = uuid.UUID(payload["sub"])
        org_id = uuid.UUID(payload["org"])
    except (ValueError, KeyError) as exc:
        raise AuthenticationError("Invalid or expired token") from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active or user.organization_id != org_id:
        raise AuthenticationError("Invalid or expired token")
    return load_principal(db, user)


# --------------------------------------------------------------------------- tokens
def issue_tokens(db: Session, user: User) -> TokenResponse:
    s = get_settings()
    _, role_names = _roles_of(db, user.id)
    access = create_access_token(user_id=user.id, organization_id=user.organization_id, roles=sorted(role_names))
    plain, hashed = new_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hashed,
            expires_at=datetime.now(UTC) + timedelta(days=s.refresh_token_expire_days),
        )
    )
    db.flush()
    return TokenResponse(access_token=access, refresh_token=plain, expires_in=s.access_token_expire_minutes * 60)


def refresh(db: Session, refresh_token: str) -> TokenResponse:
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(refresh_token)))
    now = datetime.now(UTC)
    if row is None:
        raise AuthenticationError("Invalid or expired token")
    if row.revoked_at is not None:
        # Reuse of a rotated token => assume theft, revoke the whole family for this user.
        for t in db.scalars(
            select(RefreshToken).where(RefreshToken.user_id == row.user_id, RefreshToken.revoked_at.is_(None))
        ):
            t.revoked_at = now
        db.commit()
        log_event(logger, "refresh_token_reuse_detected", level=logging.WARNING)
        raise AuthenticationError("Invalid or expired token")
    if row.expires_at < now:
        raise AuthenticationError("Invalid or expired token")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("Invalid or expired token")
    row.revoked_at = now  # rotation
    return issue_tokens(db, user)


# --------------------------------------------------------------------------- register / login
def _assign_roles(db: Session, user_id: uuid.UUID, role_names: list[str]) -> None:
    db.execute(delete(UserRole).where(UserRole.user_id == user_id))
    for name in dict.fromkeys(role_names):
        if name not in ROLE_ID_BY_NAME:
            raise AppError(f"Unknown role: {name}")
        db.add(UserRole(user_id=user_id, role_id=ROLE_ID_BY_NAME[name]))


def register_organization(db: Session, *, email: str, password: str, full_name: str, organization_name: str) -> User:
    """Public registration always creates a NEW tenant and its first admin (never joins one)."""
    slug = slugify(organization_name)
    if db.scalar(select(Organization.id).where(Organization.slug == slug)):
        raise ConflictError("Organization name is not available")
    if db.scalar(select(User.id).where(User.email == email)):
        raise ConflictError("Email is already registered")
    try:
        org = Organization(name=organization_name, slug=slug)
        db.add(org)
        db.flush()
        user = create_user(
            db,
            organization_id=org.id,
            email=email,
            password=password,
            full_name=full_name,
            roles=["admin", "employee"],
        )
        group = AccessGroup(organization_id=org.id, name=DEFAULT_GROUP, description="Every employee")
        db.add(group)
        db.flush()
        db.add(UserGroup(user_id=user.id, group_id=group.id, organization_id=org.id))
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Organization or email is not available") from exc
    return user


def create_user(
    db: Session,
    *,
    organization_id: uuid.UUID,
    email: str,
    password: str,
    full_name: str,
    roles: list[str],
) -> User:
    if db.scalar(select(User.id).where(User.email == email)):
        raise ConflictError("Email is already registered")
    user = User(
        organization_id=organization_id,
        email=email,
        password_hash=hash_password(password),
        full_name=full_name,
        is_active=True,
    )
    db.add(user)
    db.flush()
    _assign_roles(db, user.id, roles)
    db.flush()
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email))
    ok = verify_password(password, user.password_hash if user else None)
    if not ok or user is None or not user.is_active:
        # Same message and similar timing whether the account exists or not.
        raise AuthenticationError("Incorrect email or password")
    return user


# --------------------------------------------------------------------------- admin ops
def create_group(db: Session, organization_id: uuid.UUID, name: str, description: str) -> AccessGroup:
    if db.scalar(
        select(AccessGroup.id).where(AccessGroup.organization_id == organization_id, AccessGroup.name == name)
    ):
        raise ConflictError("Group already exists")
    group = AccessGroup(organization_id=organization_id, name=name, description=description)
    db.add(group)
    db.flush()
    return group


def list_groups(db: Session, organization_id: uuid.UUID) -> list[AccessGroup]:
    return list(
        db.scalars(select(AccessGroup).where(AccessGroup.organization_id == organization_id).order_by(AccessGroup.name))
    )


def _user_in_org(db: Session, organization_id: uuid.UUID, user_id: uuid.UUID) -> User:
    user = db.scalar(select(User).where(User.id == user_id, User.organization_id == organization_id))
    if user is None:
        raise NotFound("User not found")  # same answer for 'other tenant' and 'missing'
    return user


def set_user_groups(db: Session, organization_id: uuid.UUID, user_id: uuid.UUID, group_ids: list[uuid.UUID]) -> None:
    user = _user_in_org(db, organization_id, user_id)
    valid = set(
        db.scalars(
            select(AccessGroup.id).where(AccessGroup.organization_id == organization_id, AccessGroup.id.in_(group_ids))
        )
    )
    if valid != set(group_ids):
        raise NotFound("Group not found")
    db.execute(delete(UserGroup).where(UserGroup.user_id == user.id))
    for gid in valid:
        db.add(UserGroup(user_id=user.id, group_id=gid, organization_id=organization_id))
    db.flush()


def set_user_roles(
    db: Session,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    roles: list[str],
    *,
    acting_user_id: uuid.UUID,
) -> None:
    user = _user_in_org(db, organization_id, user_id)
    if user.id == acting_user_id and "admin" not in roles:
        raise AppError("Admins cannot remove their own admin role")
    _assign_roles(db, user.id, roles)
    db.flush()


def list_users(db: Session, organization_id: uuid.UUID) -> list[Principal]:
    users = db.scalars(select(User).where(User.organization_id == organization_id).order_by(User.email))
    return [load_principal(db, u) for u in users]
