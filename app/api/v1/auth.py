"""
Auth API routes.

POST /api/v1/auth/signup          — Register new account
POST /api/v1/auth/login           — Authenticate, get tokens
POST /api/v1/auth/refresh         — Rotate refresh token
POST /api/v1/auth/logout          — Revoke token family
POST /api/v1/auth/verify-email    — Confirm email with token
GET  /api/v1/auth/me              — Get current user info
"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.domain.auth.dependencies import get_current_user
from app.domain.auth.service import AuthService
from app.db.models.user import User
from app.schemas.auth import (
    LoginRequest,
    MessageResponse,
    RefreshRequest,
    SignupRequest,
    TokenResponse,
    UserResponse,
    VerifyEmailRequest,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _get_client_ip(request: Request) -> str | None:
    """Extract client IP, respecting X-Forwarded-For from trusted proxies."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _get_user_agent(request: Request) -> str | None:
    return request.headers.get("User-Agent")


@router.post("/signup", response_model=UserResponse, status_code=201)
async def signup(
    body: SignupRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    """
    Register a new user account.

    - Hashes password with Argon2id
    - Generates email verification token (logged in dev, not emailed)
    - Returns user info (no tokens — must login separately)
    """
    service = AuthService(db, settings)
    user = await service.signup(
        email=body.email,
        password=body.password,
        ip_address=_get_client_ip(request),
        user_agent=_get_user_agent(request),
    )
    return UserResponse.model_validate(user)


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    """
    Authenticate with email + password, receive access + refresh tokens.

    Security: Returns identical error and timing whether user exists or not.
    """
    service = AuthService(db, settings)
    tokens = await service.login(
        email=body.email,
        password=body.password,
        ip_address=_get_client_ip(request),
        user_agent=_get_user_agent(request),
    )
    return TokenResponse(**tokens)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    body: RefreshRequest,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    """
    Rotate refresh token. Returns new access + refresh token pair.

    If the submitted refresh token was already used (reuse detection),
    the entire token family is revoked for security.
    """
    service = AuthService(db, settings)
    tokens = await service.refresh_tokens(body.refresh_token)
    return TokenResponse(**tokens)


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """
    Revoke current token family (all tokens from this login session).
    Requires valid access token.
    """
    from app.core.security import decode_token

    # Extract family from the access token to revoke it
    auth_header = request.headers.get("Authorization", "")
    token_str = auth_header.replace("Bearer ", "")
    payload = decode_token(token_str, settings.jwt_secret_key, settings.jwt_algorithm)
    token_family = payload.get("family", str(current_user.id))

    service = AuthService(db, settings)
    await service.logout(
        user_id=str(current_user.id),
        token_family=token_family,
        ip_address=_get_client_ip(request),
        user_agent=_get_user_agent(request),
    )
    return MessageResponse(message="Logged out successfully")


@router.post("/verify-email", response_model=MessageResponse)
async def verify_email(
    body: VerifyEmailRequest,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """
    Verify email address with the token from the verification email.
    (In dev, the token is logged to console on signup.)
    """
    service = AuthService(db, settings)
    await service.verify_email(body.token)
    return MessageResponse(message="Email verified successfully")


@router.get("/me", response_model=UserResponse)
async def get_me(
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    """Get current authenticated user's info."""
    return UserResponse.model_validate(current_user)
