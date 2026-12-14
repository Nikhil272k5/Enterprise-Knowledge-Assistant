"""FastAPI dependencies: DB session bound to the caller's tenant, auth, RBAC and rate limits."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.authz import Principal
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, PermissionDenied
from app.core.rate_limit import check_rate_limit
from app.db.session import get_session_factory, set_tenant
from app.services import auth_service

_bearer = HTTPBearer(auto_error=False)


def client_ip(request: Request) -> str:
    s = get_settings()
    if s.trust_proxy_headers:  # only behind a trusted proxy that overwrites the header
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()[:64]
    return request.client.host if request.client else "unknown"


def get_db_session() -> Iterator[Session]:
    """Unauthenticated DB session (register/login/health). One transaction per request."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def ip_rate_limit(request: Request) -> None:
    check_rate_limit("ip", client_ip(request), limit=get_settings().rate_limit_ip_per_minute, window_seconds=60)


def auth_rate_limit(request: Request) -> None:
    check_rate_limit(
        "auth",
        client_ip(request),
        limit=get_settings().rate_limit_auth_per_minute,
        window_seconds=60,
    )


def get_principal(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db_session),
    _ip: None = Depends(ip_rate_limit),
) -> Principal:
    if creds is None or creds.scheme.lower() != "bearer":
        raise AuthenticationError("Not authenticated")
    principal = auth_service.principal_from_token(db, creds.credentials)
    set_tenant(db, principal.organization_id)  # PostgreSQL RLS context (defense in depth)
    return principal


def require_admin(principal: Principal = Depends(get_principal)) -> Principal:
    if not principal.is_admin:
        raise PermissionDenied("Administrator role required")
    return principal


def chat_rate_limit(principal: Principal = Depends(get_principal)) -> Principal:
    check_rate_limit(
        "chat",
        str(principal.user_id),
        limit=get_settings().rate_limit_chat_per_minute,
        window_seconds=60,
    )
    return principal


def upload_rate_limit(principal: Principal = Depends(require_admin)) -> Principal:
    check_rate_limit(
        "upload",
        str(principal.user_id),
        limit=get_settings().rate_limit_upload_per_hour,
        window_seconds=3600,
    )
    return principal
