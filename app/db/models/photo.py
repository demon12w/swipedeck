"""
Photo model — up to 6 photos per profile, ordered, one primary.

Binary stored on disk under ./storage/photos/.
Metadata (filename, content type, order) in Postgres.
Files NEVER served directly — always through signed URL + auth check.

Ref: OWASP File Upload — https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    func,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Photo(Base):
    __tablename__ = "photos"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Storage filename on disk (UUID-based, no original filename leak)
    storage_filename: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True
    )
    content_type: Mapped[str] = mapped_column(
        String(50), nullable=False  # "image/jpeg", "image/png", "image/webp"
    )
    file_size_bytes: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    # Display order (1-6)
    display_order: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    is_primary: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    profile = relationship("Profile", back_populates="photos")

    __table_args__ = (
        # Each profile has unique display_order values
        UniqueConstraint("profile_id", "display_order", name="uq_photos_profile_order"),
    )

    def __repr__(self) -> str:
        return f"<Photo id={self.id} profile={self.profile_id} order={self.display_order}>"
