"""
Profile model — one profile per user.

Stores dating preferences and location. Age computed from date_of_birth,
never stored separately. Coordinates use NUMERIC(9,6) — never float.

Ref: https://www.postgresql.org/docs/current/datatype-numeric.html
Why NUMERIC not float: float64 has ~15 significant digits, but the error
distribution is non-uniform. At 6 decimal places (~0.11m precision),
NUMERIC is exact while float can drift by ~1cm at extreme coordinates.
For distance math (Haversine), this drift compounds. NUMERIC avoids it.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Profile(Base):
    __tablename__ = "profiles"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,  # One profile per user
        nullable=False,
    )
    display_name: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    date_of_birth: Mapped[date] = mapped_column(
        Date, nullable=False
    )
    gender: Mapped[str] = mapped_column(
        String(20), nullable=False  # "male", "female", "non_binary", "other"
    )
    gender_preference: Mapped[str] = mapped_column(
        String(20), nullable=False  # "male", "female", "everyone"
    )
    bio: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    # Coordinates: NUMERIC(9,6) — max value ±999.999999
    # Latitude: -90 to 90, Longitude: -180 to 180
    # 6 decimal places ≈ 0.11 meter precision
    latitude: Mapped[Decimal] = mapped_column(
        Numeric(9, 6), nullable=False
    )
    longitude: Mapped[Decimal] = mapped_column(
        Numeric(9, 6), nullable=False
    )
    # Preferences
    max_distance_km: Mapped[int] = mapped_column(
        Integer, default=50, nullable=False
    )
    min_age: Mapped[int] = mapped_column(
        Integer, default=18, nullable=False
    )
    max_age: Mapped[int] = mapped_column(
        Integer, default=99, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # Relationships
    user = relationship("User", backref="profile", uselist=False)
    photos = relationship("Photo", back_populates="profile", cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint("min_age >= 18", name="ck_profiles_min_age"),
        CheckConstraint("max_age >= min_age", name="ck_profiles_age_range"),
        CheckConstraint("max_distance_km > 0", name="ck_profiles_max_distance"),
        CheckConstraint("latitude BETWEEN -90 AND 90", name="ck_profiles_latitude"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="ck_profiles_longitude"),
    )

    def __repr__(self) -> str:
        return f"<Profile user_id={self.user_id} name={self.display_name}>"
