"""
Rate limit events — Postgres-backed rate limiting.

Each row = one rate-limited event (login attempt, swipe, message, etc.).
Counted with windowed SQL queries to enforce per-IP and per-user limits.

# LEARNING NOTE: In production, rate limiting uses Redis INCR + EXPIRE.
# A sliding window counter in Redis is ~0.1ms (single INCR + check).
# Our Postgres approach runs COUNT(*) with a WHERE on event_time > (now - window).
# That's ~2-5ms per check with an index, and creates write amplification
# (INSERT per event + periodic cleanup). Redis also handles this with
# zero schema — just key naming conventions. The Postgres approach works
# for moderate traffic but would become a bottleneck at thousands of
# requests/second per bucket.
# Ref: https://redis.io/docs/latest/develop/use/patterns/rate-limiting/
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, func, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RateLimitEvent(Base):
    __tablename__ = "rate_limit_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Identifier: user_id for per-user limits, IP for per-IP limits
    identifier: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    # Bucket name: "auth", "swipe", "super_like", "message"
    bucket: Mapped[str] = mapped_column(
        String(50), nullable=False
    )
    event_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        # Primary query pattern: count events for (identifier, bucket) in time window
        Index("ix_rate_limit_events_lookup", "identifier", "bucket", "event_time"),
    )

    def __repr__(self) -> str:
        return f"<RateLimitEvent {self.bucket}:{self.identifier}>"
