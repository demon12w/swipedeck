"""
Auth dependencies for FastAPI route injection.

get_current_user: Extracts and validates JWT from Authorization header,
checks token isn't revoked, returns the User ORM object.

Ref: https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/
"""

import uuid

import jwt as pyjwt
import structlog
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import (
    DomainException,
    ErrorCode,
    ForbiddenError,
    TokenExpiredError,
    TokenRevokedError,
)
from app.core.security import decode_token
from app.db.base import get_db
from app.db.models.revoked_token import RevokedToken
from app.db.models.user import User

logger = structlog.get_logger()

# HTTPBearer extracts "Bearer <token>" from Authorization header
_bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    """
    FastAPI dependency: extract JWT, validate, return User.

    Checks:
    1. Token present in Authorization header
    2. Token decodes successfully (not expired, valid signature)
    3. Token type is "access" (not a refresh token — prevents token confusion)
    4. Token family not revoked
    5. User exists and is active

    Ref: RFC 8725 §3.11 — explicit token typing
    https://datatracker.ietf.org/doc/html/rfc8725#section-3.11
    """
    if credentials is None:
        raise DomainException(
            code=ErrorCode.TOKEN_INVALID,
            message="Missing authorization header",
            status_code=401,
        )

    try:
        payload = decode_token(
            credentials.credentials,
            settings.jwt_secret_key,
            settings.jwt_algorithm,
        )
    except pyjwt.ExpiredSignatureError:
        raise TokenExpiredError()
    except pyjwt.InvalidTokenError:
        raise DomainException(
            code=ErrorCode.TOKEN_INVALID,
            message="Invalid token",
            status_code=401,
        )

    # Verify token type — prevent using refresh tokens as access tokens
    if payload.get("type") != "access":
        raise DomainException(
            code=ErrorCode.TOKEN_INVALID,
            message="Invalid token type",
            status_code=401,
        )

    user_id = payload.get("sub")
    if not user_id:
        raise DomainException(
            code=ErrorCode.TOKEN_INVALID,
            message="Token missing subject",
            status_code=401,
        )

    # Check if token family is revoked (logout or reuse detection)
    token_family = payload.get("family")
    if token_family:
        family_revoked = await db.execute(
            select(RevokedToken).where(
                RevokedToken.token_identifier == token_family,
                RevokedToken.token_type == "family",
            )
        )
        if family_revoked.scalar_one_or_none() is not None:
            raise TokenRevokedError()

    # Fetch user
    result = await db.execute(
        select(User).where(User.id == uuid.UUID(user_id))
    )
    user = result.scalar_one_or_none()

    if user is None or not user.is_active:
        raise DomainException(
            code=ErrorCode.TOKEN_INVALID,
            message="User not found or inactive",
            status_code=401,
        )

    return user


async def get_current_verified_user(
    user: User = Depends(get_current_user),
) -> User:
    """Require email-verified user. Used on endpoints that need verified accounts."""
    if not user.is_email_verified:
        raise ForbiddenError("Email not verified")
    return user
