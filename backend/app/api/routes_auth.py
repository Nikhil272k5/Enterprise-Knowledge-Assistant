from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import auth_rate_limit, get_db_session, get_principal
from app.core.authz import Principal
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, NotFound, PermissionDenied
from app.db.models import Organization
from app.schemas.auth import LoginRequest, RefreshRequest, RegisterRequest, TokenResponse, UserOut
from app.services import audit_service, auth_service

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _user_out(db: Session, p: Principal) -> UserOut:
    org = db.get(Organization, p.organization_id)
    return UserOut(
        id=p.user_id,
        email=p.email,
        full_name=p.full_name,
        organization_id=p.organization_id,
        organization_name=org.name if org else "",
        roles=sorted(p.role_names),
        groups=sorted(p.group_names),
        is_admin=p.is_admin,
    )


@router.post("/register", response_model=TokenResponse, status_code=201)
def register(
    body: RegisterRequest,
    db: Session = Depends(get_db_session),
    _rl: None = Depends(auth_rate_limit),
) -> TokenResponse:
    """Creates a NEW organization and its first admin user (it never joins an existing tenant)."""
    if not get_settings().allow_public_registration:
        raise PermissionDenied("Registration is disabled. Ask an administrator for an account.")
    user = auth_service.register_organization(
        db,
        email=body.email,
        password=body.password,
        full_name=body.full_name,
        organization_name=body.organization_name.strip(),
    )
    audit_service.record(
        db, organization_id=user.organization_id, user_id=user.id, event_type="register", decision="allowed"
    )
    return auth_service.issue_tokens(db, user)


@router.post("/login", response_model=TokenResponse)
def login(
    body: LoginRequest, db: Session = Depends(get_db_session), _rl: None = Depends(auth_rate_limit)
) -> TokenResponse:
    try:
        user = auth_service.authenticate(db, body.email, body.password)
    except AuthenticationError:
        db.rollback()
        raise
    audit_service.record(
        db, organization_id=user.organization_id, user_id=user.id, event_type="login", decision="allowed"
    )
    return auth_service.issue_tokens(db, user)


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    body: RefreshRequest,
    db: Session = Depends(get_db_session),
    _rl: None = Depends(auth_rate_limit),
) -> TokenResponse:
    return auth_service.refresh(db, body.refresh_token)


@router.get("/me", response_model=UserOut)
def me(p: Principal = Depends(get_principal), db: Session = Depends(get_db_session)) -> UserOut:
    if db.get(Organization, p.organization_id) is None:
        raise NotFound("Organization not found")
    return _user_out(db, p)
