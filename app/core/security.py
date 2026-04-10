"""
Security utilities: password hashing and JWT token management.

Password hashing: Argon2id via argon2-cffi.
Parameters from OWASP Password Storage Cheat Sheet (2024):
  - time_cost=3, memory_cost=65536 (64 MiB), parallelism=4
  - Ref: https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#argon2id

JWT: HS256 with strong secret from env.
  - Access token: 15 min
  - Refresh token: 30 days, rotating with family-based reuse detection
  - Ref: RFC 8725 — https://datatracker.ietf.org/doc/html/rfc8725
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import VerificationError, VerifyMismatchError

# ── Argon2id configuration ───────────────────────────────────────────────────
# OWASP recommended params for Argon2id (2024):
# time_cost=3, memory_cost=65536 (64 MiB), parallelism=4
# Ref: https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#argon2id
_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,  # 64 MiB
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,  # Argon2id — recommended by OWASP
)

# Dummy hash for timing-safe login — always run verify even if user doesn't exist.
# This prevents user enumeration via timing side-channel.
# Ref: https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#authentication-responses
DUMMY_HASH = _hasher.hash("dummy-password-for-timing-safety")


def hash_password(password: str) -> str:
    """Hash a plaintext password with Argon2id."""
    return _hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verify plaintext against Argon2id hash.
    Returns False on mismatch (never raises to caller).
    """
    try:
        return _hasher.verify(hashed_password, plain_password)
    except (VerifyMismatchError, VerificationError):
        return False


def check_needs_rehash(hashed_password: str) -> bool:
    """Check if hash parameters are outdated and need rehashing on next login."""
    return _hasher.check_needs_rehash(hashed_password)


# ── JWT ──────────────────────────────────────────────────────────────────────


def create_access_token(
    subject: str,
    secret_key: str,
    algorithm: str = "HS256",
    expires_minutes: int = 15,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """
    Create a short-lived access token.

    Claims:
        sub: user ID
        exp: expiry
        iat: issued at
        type: "access"

    Ref: RFC 8725 §3.11 — use explicit typing to prevent token confusion
    https://datatracker.ietf.org/doc/html/rfc8725#section-3.11
    """
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": now,
        "exp": now + timedelta(minutes=expires_minutes),
        "type": "access",
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, secret_key, algorithm=algorithm)


def create_refresh_token(
    subject: str,
    token_family: str,
    secret_key: str,
    algorithm: str = "HS256",
    expires_days: int = 30,
) -> str:
    """
    Create a long-lived refresh token with family tracking.

    The token_family field enables reuse detection:
    - Each refresh token belongs to a family (set on first login)
    - On rotation, new token keeps same family
    - If a used token is presented again, entire family is revoked

    Ref: OAuth 2.0 Security BCP §4.14 — Refresh Token Protection
    https://datatracker.ietf.org/doc/html/draft-ietf-oauth-security-topics#section-4.14
    """
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": now,
        "exp": now + timedelta(days=expires_days),
        "type": "refresh",
        "family": token_family,
    }
    return jwt.encode(payload, secret_key, algorithm=algorithm)


def decode_token(
    token: str,
    secret_key: str,
    algorithm: str = "HS256",
) -> dict[str, Any]:
    """
    Decode and validate a JWT.

    Raises jwt.ExpiredSignatureError if expired.
    Raises jwt.InvalidTokenError for any other issue.

    Ref: RFC 8725 §3.1 — always validate exp
    https://datatracker.ietf.org/doc/html/rfc8725#section-3.1
    """
    return jwt.decode(
        token,
        secret_key,
        algorithms=[algorithm],
        options={"require": ["sub", "exp", "iat", "type"]},
    )
