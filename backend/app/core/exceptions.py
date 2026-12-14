"""Application errors. Messages are always safe to show to end users."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import log_event, request_id_ctx

logger = logging.getLogger(__name__)


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, *, headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.headers = headers


class AuthenticationError(AppError):
    status_code = 401
    code = "unauthorized"


class PermissionDenied(AppError):
    status_code = 403
    code = "forbidden"


class NotFound(AppError):
    """Used for both 'does not exist' and 'exists but you may not see it' (no existence oracle)."""

    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class PayloadTooLarge(AppError):
    status_code = 413
    code = "payload_too_large"


class UnsupportedMedia(AppError):
    status_code = 415
    code = "unsupported_media_type"


class RateLimited(AppError):
    status_code = 429
    code = "rate_limited"


class ProviderError(Exception):
    """Raised by LLM/embedding/rerank providers. `transient` controls retries."""

    def __init__(self, message: str, *, transient: bool, category: str = "provider_error") -> None:
        super().__init__(message)
        self.transient = transient
        self.category = category


def _body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message, "request_id": request_id_ctx.get()}}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=_body(exc.code, exc.message), headers=exc.headers)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        message = {401: "Not authenticated", 404: "Not found", 405: "Method not allowed"}.get(
            exc.status_code, "Request failed"
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=_body("http_error", message),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Only field locations + generic type; never echo submitted values back.
        details = [{"loc": [str(p) for p in e.get("loc", [])], "type": e.get("type")} for e in exc.errors()]
        body = _body("validation_error", "Invalid request")
        body["error"]["details"] = details
        return JSONResponse(status_code=422, content=body)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log_event(
            logger,
            "unhandled_exception",
            level=logging.ERROR,
            error_type=type(exc).__name__,
        )
        logger.error("unhandled_exception", exc_info=exc)
        return JSONResponse(status_code=500, content=_body("internal_error", "Internal server error"))
