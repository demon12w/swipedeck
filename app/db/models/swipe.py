"""
Swipe model — append-only record of swipe actions.

One row per (swiper, swipee) pair, enforced by unique constraint.
Types: LIKE, PASS, SUPER_LIKE.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Swipe(Base):
    __tablename__ = "swipes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    swiper_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    swipee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    # "LIKE", "PASS", "SUPER_LIKE"
    swipe_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        # One swipe per (swiper, swipee) pair — append-only, no re-swipe
        UniqueConstraint("swiper_id", "swipee_id", name="uq_swipes_pair"),
    )

    def __repr__(self) -> str:
        return f"<Swipe {self.swiper_id} -> {self.swipee_id} ({self.swipe_type})>"
