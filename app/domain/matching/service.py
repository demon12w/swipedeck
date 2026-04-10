"""
Matching service — swipe processing with atomic match creation.

When user B likes user A, and A already liked B:
1. Insert B's swipe
2. Check for reciprocal like
3. Create match with canonical ordering (low_id < high_id)
All in the SAME transaction.

Race condition handling:
When two users like each other simultaneously, both transactions will try
to create the match. The unique constraint on (user_low_id, user_high_id)
ensures only one succeeds. The failing transaction catches the IntegrityError
and returns the existing match.

Ref: PostgreSQL explicit locking — https://www.postgresql.org/docs/current/explicit-locking.html
Ref: PostgreSQL transaction isolation — https://www.postgresql.org/docs/current/transaction-iso.html
"""

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select, and_, func, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    DomainException,
    ErrorCode,
    ForbiddenError,
    NotFoundError,
    RateLimitError,
)
from app.db.models.audit_log import AuditLog
from app.db.models.block import Block
from app.db.models.match import Match
from app.db.models.swipe import Swipe
from app.db.models.user import User

logger = structlog.get_logger()


class MatchingService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    async def process_swipe(
        self,
        swiper_id: uuid.UUID,
        swipee_id: uuid.UUID,
        swipe_type: str,
    ) -> dict:
        """
        Process a swipe action. Returns swipe result + match info if mutual.

        Steps:
        1. Validate (not self, not blocked, not already swiped)
        2. Check daily limits (swipes and super likes)
        3. Insert swipe
        4. If LIKE or SUPER_LIKE, check for reciprocal → create match atomically
        """
        # Can't swipe self
        if swiper_id == swipee_id:
            raise DomainException(
                code=ErrorCode.CANNOT_SWIPE_SELF,
                message="Cannot swipe yourself",
                status_code=400,
            )

        # Check swipee exists
        swipee = await self.db.execute(
            select(User).where(User.id == swipee_id, User.is_active == True)
        )
        if swipee.scalar_one_or_none() is None:
            raise NotFoundError("User")

        # Check not blocked
        block_check = await self.db.execute(
            select(Block).where(
                ((Block.blocker_id == swiper_id) & (Block.blocked_id == swipee_id))
                | ((Block.blocker_id == swipee_id) & (Block.blocked_id == swiper_id))
            )
        )
        if block_check.scalar_one_or_none() is not None:
            raise ForbiddenError("Cannot interact with this user")

        # Check not already swiped
        existing = await self.db.execute(
            select(Swipe).where(
                Swipe.swiper_id == swiper_id,
                Swipe.swipee_id == swipee_id,
            )
        )
        if existing.scalar_one_or_none() is not None:
            raise ConflictError("Already swiped on this user")

        # Check daily swipe limit
        # LEARNING NOTE: In production, this counter would be a Redis key with
        # INCR + EXPIRE (TTL = end of day). O(1) per check.
        # Our Postgres COUNT(*) with time window is O(log n) with the index,
        # and creates a sequential scan if the index isn't used well.
        # At 1000 swipes/sec, Redis handles it effortlessly; Postgres would
        # need connection pooling tuning and might bottleneck on write I/O.
        twenty_four_hours_ago = datetime.now(UTC) - timedelta(hours=24)
        swipe_count_result = await self.db.execute(
            select(func.count()).select_from(Swipe).where(
                Swipe.swiper_id == swiper_id,
                Swipe.created_at >= twenty_four_hours_ago,
            )
        )
        swipe_count = swipe_count_result.scalar() or 0

        if swipe_count >= self.settings.daily_swipe_limit:
            raise RateLimitError(code=ErrorCode.DAILY_SWIPE_LIMIT)

        # Super like daily limit
        if swipe_type == "SUPER_LIKE":
            super_count_result = await self.db.execute(
                select(func.count()).select_from(Swipe).where(
                    Swipe.swiper_id == swiper_id,
                    Swipe.swipe_type == "SUPER_LIKE",
                    Swipe.created_at >= twenty_four_hours_ago,
                )
            )
            super_count = super_count_result.scalar() or 0
            if super_count >= self.settings.daily_super_like_limit:
                raise RateLimitError(code=ErrorCode.DAILY_SUPER_LIKE_LIMIT)

        # Insert swipe
        swipe = Swipe(
            swiper_id=swiper_id,
            swipee_id=swipee_id,
            swipe_type=swipe_type,
        )
        self.db.add(swipe)
        await self.db.flush()

        # Check for mutual like (match)
        match_result = None
        if swipe_type in ("LIKE", "SUPER_LIKE"):
            match_result = await self._check_and_create_match(swiper_id, swipee_id)

        return {
            "swipe_id": swipe.id,
            "swipe_type": swipe_type,
            "is_match": match_result is not None,
            "match_id": match_result.id if match_result else None,
        }

    async def _check_and_create_match(
        self,
        swiper_id: uuid.UUID,
        swipee_id: uuid.UUID,
    ) -> Match | None:
        """
        Check for reciprocal like and create match atomically.

        Uses canonical ordering (low < high) to prevent duplicate matches.
        Handles the race condition where both users swipe simultaneously:
        the unique constraint ensures only one match row is created.
        """
        # Check if the other user already liked us
        reciprocal = await self.db.execute(
            select(Swipe).where(
                Swipe.swiper_id == swipee_id,
                Swipe.swipee_id == swiper_id,
                Swipe.swipe_type.in_(["LIKE", "SUPER_LIKE"]),
            )
        )
        if reciprocal.scalar_one_or_none() is None:
            return None  # No reciprocal like yet

        # Mutual like — create match with canonical ordering
        low_id = min(swiper_id, swipee_id)
        high_id = max(swiper_id, swipee_id)

        match = Match(
            user_low_id=low_id,
            user_high_id=high_id,
        )

        try:
            self.db.add(match)
            await self.db.flush()

            # Audit log
            self.db.add(AuditLog(
                actor_id=swiper_id,
                action="match_created",
                resource=f"match:{match.id}",
                metadata_json={"user_low_id": str(low_id), "user_high_id": str(high_id)},
            ))

            await logger.info(
                "match_created",
                match_id=str(match.id),
                user_low_id=str(low_id),
                user_high_id=str(high_id),
            )

            return match

        except IntegrityError:
            # Race condition: other transaction already created the match
            await self.db.rollback()
            existing = await self.db.execute(
                select(Match).where(
                    Match.user_low_id == low_id,
                    Match.user_high_id == high_id,
                )
            )
            return existing.scalar_one_or_none()

    async def get_user_matches(
        self,
        user_id: uuid.UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Match]:
        """Get all active matches for a user."""
        result = await self.db.execute(
            select(Match)
            .where(
                Match.is_active == True,
                (Match.user_low_id == user_id) | (Match.user_high_id == user_id),
            )
            .order_by(Match.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())
