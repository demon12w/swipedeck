"""
Message model — text messages scoped to a match.

No group chat. No media in v1. Read receipts via read_at timestamp.
Clients poll GET /matches/{id}/messages?after={cursor} for new messages.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text, func, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    match_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
    )
    sender_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(
        Text, nullable=False
    )
    read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        # Primary query: messages in a match after a cursor, ordered by time
        Index("ix_messages_match_created", "match_id", "created_at"),
        Index("ix_messages_sender", "sender_id"),
    )

    def __repr__(self) -> str:
        return f"<Message {self.id} match={self.match_id} sender={self.sender_id}>"
