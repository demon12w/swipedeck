"""
Structured error model.

Every domain error maps to a stable ErrorCode enum value.
Clients receive { "error": { "code": "...", "message": "..." } }.
5xx responses carry a correlation_id and nothing else — never leak internals.
"""

from enum import StrEnum
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


class ErrorCode(StrEnum):
    """Stable error codes. Add new entries, never rename or remove."""

    # ── Auth ─────────────────────────────────────────────
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    TOKEN_EXPIRED = "TOKEN_EXPIRED"
    TOKEN_INVALID = "TOKEN_INVALID"
    TOKEN_REVOKED = "TOKEN_REVOKED"
    EMAIL_NOT_VERIFIED = "EMAIL_NOT_VERIFIED"
    EMAIL_ALREADY_EXISTS = "EMAIL_ALREADY_EXISTS"
    REFRESH_TOKEN_REUSE = "REFRESH_TOKEN_REUSE"

    # ── Validation ───────────────────────────────────────
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INVALID_FILE_TYPE = "INVALID_FILE_TYPE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"

    # ── Resources ────────────────────────────────────────
    NOT_FOUND = "NOT_FOUND"
    ALREADY_EXISTS = "ALREADY_EXISTS"
    FORBIDDEN = "FORBIDDEN"

    # ── Rate Limiting ────────────────────────────────────
    RATE_LIMITED = "RATE_LIMITED"
    DAILY_SWIPE_LIMIT = "DAILY_SWIPE_LIMIT"
    DAILY_SUPER_LIKE_LIMIT = "DAILY_SUPER_LIKE_LIMIT"

    # ── Business Logic ───────────────────────────────────
    CANNOT_SWIPE_SELF = "CANNOT_SWIPE_SELF"
    ALREADY_SWIPED = "ALREADY_SWIPED"
    NOT_MATCHED = "NOT_MATCHED"
    USER_BLOCKED = "USER_BLOCKED"
    MAX_PHOTOS_REACHED = "MAX_PHOTOS_REACHED"
    PROFILE_INCOMPLETE = "PROFILE_INCOMPLETE"

    # ── Server ───────────────────────────────────────────
    INTERNAL_ERROR = "INTERNAL_ERROR"


class DomainException(Exception):
    """Base for all domain errors. Maps to an HTTP status + error code."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        status_code: int = 400,
        *,
        headers: dict[str, str] | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        self.headers = headers
        self.detail = detail  # Extra context for logging, NOT sent to client
        super().__init__(message)


# ── Concrete exceptions ──────────────────────────────────────────────────────


class AuthenticationError(DomainException):
    def __init__(self, message: str = "Invalid credentials") -> None:
        super().__init__(
            code=ErrorCode.INVALID_CREDENTIALS,
            message=message,
            status_code=401,
        )


class TokenExpiredError(DomainException):
    def __init__(self) -> None:
        super().__init__(
            code=ErrorCode.TOKEN_EXPIRED,
            message="Token has expired",
            status_code=401,
        )


class TokenRevokedError(DomainException):
    def __init__(self) -> None:
        super().__init__(
            code=ErrorCode.TOKEN_REVOKED,
            message="Token has been revoked",
            status_code=401,
        )


class ForbiddenError(DomainException):
    def __init__(self, message: str = "Access denied") -> None:
        super().__init__(
            code=ErrorCode.FORBIDDEN,
            message=message,
            status_code=403,
        )


class NotFoundError(DomainException):
    def __init__(self, resource: str = "Resource") -> None:
        super().__init__(
            code=ErrorCode.NOT_FOUND,
            message=f"{resource} not found",
            status_code=404,
        )


class ConflictError(DomainException):
    def __init__(self, message: str = "Resource already exists") -> None:
        super().__init__(
            code=ErrorCode.ALREADY_EXISTS,
            message=message,
            status_code=409,
        )


class RateLimitError(DomainException):
    def __init__(
        self, code: ErrorCode = ErrorCode.RATE_LIMITED, retry_after: int = 60
    ) -> None:
        super().__init__(
            code=code,
            message="Rate limit exceeded",
            status_code=429,
            headers={"Retry-After": str(retry_after)},
        )


# ── Exception handler for FastAPI ────────────────────────────────────────────


async def domain_exception_handler(request: Request, exc: DomainException) -> JSONResponse:
    """Convert DomainException to a clean JSON response."""
    import structlog

    logger = structlog.get_logger()

    # Log 4xx at warning, but don't leak to client
    if exc.status_code < 500:
        await logger.warning(
            "domain_error",
            error_code=exc.code,
            message=exc.message,
            status_code=exc.status_code,
            path=str(request.url.path),
        )
    else:
        await logger.error(
            "domain_error",
            error_code=exc.code,
            message=exc.message,
            status_code=exc.status_code,
            path=str(request.url.path),
        )

    body: dict[str, Any] = {
        "error": {
            "code": exc.code,
            "message": exc.message,
        }
    }

    return JSONResponse(
        status_code=exc.status_code,
        content=body,
        headers=exc.headers,
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Catch-all for unhandled exceptions.
    Returns correlation_id only — never leak stack traces or SQL errors.
    """
    import structlog

    logger = structlog.get_logger()
    # correlation_id is injected by middleware into structlog context
    correlation_id = structlog.contextvars.get_contextvars().get("correlation_id", "unknown")

    await logger.error(
        "unhandled_exception",
        exc_type=type(exc).__name__,
        exc_message=str(exc),
        path=str(request.url.path),
    )

    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": ErrorCode.INTERNAL_ERROR,
                "message": "Internal server error",
                "correlation_id": correlation_id,
            }
        },
    )
