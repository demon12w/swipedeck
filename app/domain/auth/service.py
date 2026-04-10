"""
Auth domain service — all auth business logic lives here.

Handles: signup, login, token refresh with family reuse detection,
email verification (stub), logout, password reset (stub).

Token family reuse detection (OAuth 2.0 Security BCP §4.14):
- Each login creates a new token family (random UUID).
- On refresh, the old refresh token is revoked and a new one is issued
  in the same family.
- If a refresh token that was already used is presented again, the ENTIRE
  family is revoked (all tokens in that family become invalid).
- This detects token theft: if an attacker steals a refresh token and uses
  it, the legitimate user's next refresh attempt will trigger family revocation.

Ref: https://datatracker.ietf.org/doc/html/draft-ietf-oauth-security-topics#section-4.14
"""

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import (
    AuthenticationError,
    ConflictError,
    DomainException,
    ErrorCode,
    NotFoundError,
    TokenExpiredError,
    TokenRevokedError,
)
from app.core.security import (
    DUMMY_HASH,
    check_needs_rehash,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.db.models.audit_log import AuditLog
from app.db.models.revoked_token import RevokedToken
from app.db.models.user import User

logger = structlog.get_logger()


class AuthService:
    """Stateless auth service. Takes a DB session + settings per call."""

    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    # ── Signup ───────────────────────────────────────────

    async def signup(
        self, email: str, password: str, ip_address: str | None = None, user_agent: str | None = None
    ) -> User:
        """
        Register a new user.
        - Hash password with Argon2id
        - Generate email verification token (stub: logged, not emailed)
        - Write audit log entry
        """
        # Check if email exists
        existing = await self.db.execute(
            select(User).where(User.email == email.lower())
        )
        if existing.scalar_one_or_none() is not None:
            raise ConflictError("Email already registered")

        # Create user
        verification_token = str(uuid.uuid4())
        user = User(
            email=email.lower(),
            password_hash=hash_password(password),
            email_verification_token=verification_token,
        )
        self.db.add(user)
        await self.db.flush()  # Get user.id without committing

        # Stub email sender — log the verification token
        # In production, this would send an actual email via SMTP/SES/etc.
        await logger.info(
            "email_verification_token_generated",
            user_id=str(user.id),
            # Token logged in dev only — the logging redactor would strip
            # this in production if "token" is in the redacted fields list.
            verification_token=verification_token,
        )

        # Audit log
        self.db.add(AuditLog(
            actor_id=user.id,
            action="signup",
            resource=f"user:{user.id}",
            ip_address=ip_address,
            user_agent=user_agent,
        ))

        return user

    # ── Email verification ───────────────────────────────

    async def verify_email(self, token: str) -> User:
        """Mark user's email as verified if token matches."""
        result = await self.db.execute(
            select(User).where(User.email_verification_token == token)
        )
        user = result.scalar_one_or_none()
        if user is None:
            raise NotFoundError("Verification token")

        user.is_email_verified = True
        user.email_verification_token = None
        return user

    # ── Login ────────────────────────────────────────────

    async def login(
        self, email: str, password: str, ip_address: str | None = None, user_agent: str | None = None
    ) -> dict:
        """
        Authenticate user and return token pair.

        Brute-force & enumeration resistance:
        - Always run Argon2 verify (even if user not found) so timing is identical.
        - Return same error message whether user exists or not.
        Ref: https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html
        """
        result = await self.db.execute(
            select(User).where(User.email == email.lower())
        )
        user = result.scalar_one_or_none()

        if user is None:
            # Run Argon2 against dummy hash to match timing of real verification.
            # This prevents attackers from determining whether an email is registered
            # by measuring response time differences.
            verify_password("dummy-password", DUMMY_HASH)
            raise AuthenticationError()

        if not verify_password(password, user.password_hash):
            raise AuthenticationError()

        if not user.is_active:
            raise AuthenticationError("Account is deactivated")

        # Rehash if Argon2 params have been upgraded since this hash was created
        if check_needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)

        # Create token family for this login session
        token_family = str(uuid.uuid4())
        tokens = self._create_token_pair(str(user.id), token_family)

        # Audit log
        self.db.add(AuditLog(
            actor_id=user.id,
            action="login",
            resource=f"user:{user.id}",
            ip_address=ip_address,
            user_agent=user_agent,
        ))

        return tokens

    # ── Token refresh ────────────────────────────────────

    async def refresh_tokens(self, refresh_token_str: str) -> dict:
        """
        Rotate refresh token. Implements family-based reuse detection.

        Flow:
        1. Decode the refresh token
        2. Check if the token family has been revoked → if so, reject
        3. Check if THIS specific token has been revoked (already used)
           → if so, revoke ENTIRE family (theft detected!) and reject
        4. Revoke the old refresh token
        5. Issue new token pair in same family

        Ref: OAuth 2.0 Security BCP §4.14
        https://datatracker.ietf.org/doc/html/draft-ietf-oauth-security-topics#section-4.14
        """
        import jwt as pyjwt

        try:
            payload = decode_token(
                refresh_token_str,
                self.settings.jwt_secret_key,
                self.settings.jwt_algorithm,
            )
        except pyjwt.ExpiredSignatureError:
            raise TokenExpiredError()
        except pyjwt.InvalidTokenError:
            raise DomainException(
                code=ErrorCode.TOKEN_INVALID,
                message="Invalid refresh token",
                status_code=401,
            )

        if payload.get("type") != "refresh":
            raise DomainException(
                code=ErrorCode.TOKEN_INVALID,
                message="Not a refresh token",
                status_code=401,
            )

        user_id = payload["sub"]
        token_family = payload.get("family", "")
        # Use iat (issued at) as unique identifier for this specific token
        token_iat = str(payload.get("iat", ""))

        # Check if entire family is revoked
        family_revoked = await self.db.execute(
            select(RevokedToken).where(
                RevokedToken.token_identifier == token_family,
                RevokedToken.token_type == "family",
            )
        )
        if family_revoked.scalar_one_or_none() is not None:
            raise TokenRevokedError()

        # Check if THIS specific token was already used (reuse detection)
        token_id = f"{token_family}:{token_iat}"
        token_revoked = await self.db.execute(
            select(RevokedToken).where(
                RevokedToken.token_identifier == token_id,
                RevokedToken.token_type == "refresh",
            )
        )
        if token_revoked.scalar_one_or_none() is not None:
            # REUSE DETECTED — revoke entire family
            await logger.warning(
                "refresh_token_reuse_detected",
                user_id=user_id,
                token_family=token_family,
            )
            self.db.add(RevokedToken(
                token_identifier=token_family,
                token_type="family",
                user_id=uuid.UUID(user_id),
                reason="reuse_detected",
                cleanup_after=datetime.now(UTC) + timedelta(days=self.settings.jwt_refresh_token_expire_days),
            ))
            raise DomainException(
                code=ErrorCode.REFRESH_TOKEN_REUSE,
                message="Token reuse detected. All sessions revoked for security.",
                status_code=401,
            )

        # Revoke this specific refresh token (mark as used)
        self.db.add(RevokedToken(
            token_identifier=token_id,
            token_type="refresh",
            user_id=uuid.UUID(user_id),
            reason="refresh_rotation",
            cleanup_after=datetime.now(UTC) + timedelta(days=self.settings.jwt_refresh_token_expire_days),
        ))

        # Issue new pair in same family
        return self._create_token_pair(user_id, token_family)

    # ── Logout ───────────────────────────────────────────

    async def logout(
        self, user_id: str, token_family: str, ip_address: str | None = None, user_agent: str | None = None
    ) -> None:
        """Revoke entire token family on logout."""
        self.db.add(RevokedToken(
            token_identifier=token_family,
            token_type="family",
            user_id=uuid.UUID(user_id),
            reason="logout",
            cleanup_after=datetime.now(UTC) + timedelta(days=self.settings.jwt_refresh_token_expire_days),
        ))

        # Audit log
        self.db.add(AuditLog(
            actor_id=uuid.UUID(user_id),
            action="logout",
            resource=f"user:{user_id}",
            ip_address=ip_address,
            user_agent=user_agent,
        ))

    # ── Password reset (stub) ────────────────────────────

    async def request_password_reset(self, email: str) -> None:
        """
        Generate password reset token. Stub: logs token, doesn't email.
        Always returns success to prevent email enumeration.
        """
        result = await self.db.execute(
            select(User).where(User.email == email.lower())
        )
        user = result.scalar_one_or_none()

        if user is None:
            # Don't reveal whether email exists
            return

        reset_token = str(uuid.uuid4())
        # In production: store hashed reset token with expiry, send via email
        await logger.info(
            "password_reset_token_generated",
            user_id=str(user.id),
            reset_token=reset_token,
        )

    async def confirm_password_reset(self, token: str, new_password: str) -> None:
        """
        Stub: In production, verify the reset token, update password, revoke all sessions.
        Not fully implemented in v1 — email sending is out of scope.
        """
        raise DomainException(
            code=ErrorCode.NOT_FOUND,
            message="Password reset not fully implemented in v1 (email sending out of scope)",
            status_code=501,
        )

    # ── Helpers ──────────────────────────────────────────

    def _create_token_pair(self, user_id: str, token_family: str) -> dict:
        """Create access + refresh token pair."""
        access_token = create_access_token(
            subject=user_id,
            secret_key=self.settings.jwt_secret_key,
            algorithm=self.settings.jwt_algorithm,
            expires_minutes=self.settings.jwt_access_token_expire_minutes,
            extra_claims={"family": token_family},
        )
        refresh_token = create_refresh_token(
            subject=user_id,
            token_family=token_family,
            secret_key=self.settings.jwt_secret_key,
            algorithm=self.settings.jwt_algorithm,
            expires_days=self.settings.jwt_refresh_token_expire_days,
        )
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": self.settings.jwt_access_token_expire_minutes * 60,
        }
