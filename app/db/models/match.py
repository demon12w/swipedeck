"""
Match model — created atomically when mutual likes are detected.

Canonical ordering: user_low_id < user_high_id prevents duplicate matches.
Created in the same transaction as the swipe that triggers it.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint, func, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Match(Base):
    __tablename__ = "matches"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Canonical ordering: user_low_id < user_high_id
    user_low_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_high_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Soft-hide for blocks (messages still in DB for moderation)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        # Prevent duplicate matches between same pair
        UniqueConstraint("user_low_id", "user_high_id", name="uq_matches_pair"),
    )

    def __repr__(self) -> str:
        return f"<Match {self.user_low_id} <-> {self.user_high_id}>"
