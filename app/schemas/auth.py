"""
Auth request/response schemas.

Separate Create/Update/Read schemas to prevent mass assignment.
All use extra="forbid" to reject unknown fields.
Ref: https://docs.pydantic.dev/latest/concepts/models/#extra-fields
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


# ── Request schemas ──────────────────────────────────────────────


class SignupRequest(BaseModel):
    """POST /api/v1/auth/signup"""
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., description="User email address")
    password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="Password (8-128 chars)",
    )


class LoginRequest(BaseModel):
    """POST /api/v1/auth/login"""
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    """POST /api/v1/auth/refresh"""
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., min_length=1)


class VerifyEmailRequest(BaseModel):
    """POST /api/v1/auth/verify-email"""
    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=1)


class PasswordResetRequestSchema(BaseModel):
    """POST /api/v1/auth/password-reset/request"""
    model_config = ConfigDict(extra="forbid")

    email: EmailStr


class PasswordResetConfirmSchema(BaseModel):
    """POST /api/v1/auth/password-reset/confirm"""
    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)


# ── Response schemas ─────────────────────────────────────────────


class TokenResponse(BaseModel):
    """Returned on login and refresh."""
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(..., description="Access token TTL in seconds")


class UserResponse(BaseModel):
    """Public user info (never includes password_hash)."""
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    is_email_verified: bool
    created_at: datetime


class MessageResponse(BaseModel):
    """Generic success message."""
    message: str
