"""
Rate limiting service — Postgres-backed.

Per-IP on auth endpoints, per-user on swipe/message endpoints.
Uses rate_limit_events table with windowed COUNT queries.

# LEARNING NOTE: This entire module would be ~20 lines with Redis.
# Redis approach: INCR key (auto-creates if missing), EXPIRE key <window>.
# Check: if GET key > limit, reject. Total latency: ~0.2ms.
#
# Our Postgres approach:
# 1. INSERT INTO rate_limit_events (identifier, bucket, event_time)
# 2. SELECT COUNT(*) WHERE identifier=X AND bucket=Y AND event_time > (now - window)
# 3. Periodic DELETE WHERE event_time < (now - window) to prevent table bloat
#
# Postgres cost: ~3-5ms per check (INSERT + COUNT with index scan).
# At 100 req/sec this works fine. At 10,000 req/sec, you need Redis.
# The write amplification (INSERT per request + periodic DELETE) also
# creates vacuum pressure in Postgres that doesn't exist in Redis.
#
# Ref: https://redis.io/docs/latest/develop/use/patterns/rate-limiting/
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import RateLimitError, ErrorCode
from app.db.models.rate_limit_event import RateLimitEvent


async def check_rate_limit(
    db: AsyncSession,
    identifier: str,
    bucket: str,
    max_requests: int,
    window_seconds: int,
) -> None:
    """
    Check and record a rate-limited action.

    Args:
        db: Database session
        identifier: Who (IP address or user ID)
        bucket: What kind of action ("auth", "swipe", "message")
        max_requests: Max allowed in window
        window_seconds: Rolling window in seconds

    Raises:
        RateLimitError: If limit exceeded
    """
    window_start = datetime.now(UTC) - timedelta(seconds=window_seconds)

    # Count recent events in this bucket
    result = await db.execute(
        select(func.count()).select_from(RateLimitEvent).where(
            RateLimitEvent.identifier == identifier,
            RateLimitEvent.bucket == bucket,
            RateLimitEvent.event_time >= window_start,
        )
    )
    count = result.scalar() or 0

    if count >= max_requests:
        # Ref: RFC 6585 §4 — 429 Too Many Requests
        # https://datatracker.ietf.org/doc/html/rfc6585#section-4
        raise RateLimitError(
            code=ErrorCode.RATE_LIMITED,
            retry_after=window_seconds,
        )

    # Record this event
    db.add(RateLimitEvent(
        identifier=identifier,
        bucket=bucket,
    ))
    await db.flush()


async def cleanup_old_events(db: AsyncSession, max_age_hours: int = 25) -> int:
    """
    Delete rate limit events older than max_age_hours.
    Should be called periodically (e.g., every hour via a background task).

    Returns number of deleted rows.
    """
    cutoff = datetime.now(UTC) - timedelta(hours=max_age_hours)
    result = await db.execute(
        delete(RateLimitEvent).where(RateLimitEvent.event_time < cutoff)
    )
    return result.rowcount  # type: ignore[return-value]
