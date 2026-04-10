"""
Revoked token denylist — Postgres-backed.

Stores JTI (JWT ID) or token family IDs that have been revoked.
A periodic cleanup job should delete rows past `cleanup_after`.

# LEARNING NOTE: In production, this would be a Redis SET with TTL per entry.
# Redis SISMEMBER is O(1) and ~0.1ms. Our Postgres lookup is O(log n) via
# index and ~2-5ms. For a learning project this is fine, but at scale
# (millions of active tokens) the per-request overhead adds up.
# Redis also auto-expires entries (TTL), while we need a cleanup job.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, func, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RevokedToken(Base):
    __tablename__ = "revoked_tokens"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Either a specific token's JTI or a token family ID
    token_identifier: Mapped[str] = mapped_column(
        String(255), nullable=False, index=True
    )
    # "access", "refresh", or "family" — tells us what was revoked
    token_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )
    # User who owned the token
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    # Why revoked: "logout", "refresh_rotation", "reuse_detected", "password_change"
    reason: Mapped[str] = mapped_column(
        String(50), nullable=False
    )
    revoked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # When it's safe to delete this row (token would have expired anyway)
    cleanup_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    __table_args__ = (
        Index("ix_revoked_tokens_user_id", "user_id"),
    )

    def __repr__(self) -> str:
        return f"<RevokedToken {self.token_type}:{self.token_identifier}>"
