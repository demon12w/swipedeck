"""
Report model — user reports for moderation.

No auto-action in v1. status field for future moderation panel.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    reporter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,  # SET NULL if reporter deletes account
    )
    reported_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,  # SET NULL if reported user deletes account
    )
    # Reason enum: SPAM, HARASSMENT, FAKE_PROFILE, INAPPROPRIATE_CONTENT,
    # UNDERAGE, SCAM, OTHER
    reason: Mapped[str] = mapped_column(
        String(50), nullable=False
    )
    description: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    # PENDING, REVIEWED, DISMISSED
    status: Mapped[str] = mapped_column(
        String(20), default="PENDING", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_reports_status", "status"),
        Index("ix_reports_reported_id", "reported_id"),
    )

    def __repr__(self) -> str:
        return f"<Report {self.reporter_id} -> {self.reported_id} ({self.reason})>"
