"""
Profile request/response schemas.

Separate Create, Update, Read schemas to prevent mass assignment.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProfileCreate(BaseModel):
    """POST /api/v1/profiles"""
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(..., min_length=1, max_length=100)
    date_of_birth: date = Field(..., description="YYYY-MM-DD, must be 18+")
    gender: str = Field(..., pattern="^(male|female|non_binary|other)$")
    gender_preference: str = Field(..., pattern="^(male|female|everyone)$")
    bio: str | None = Field(None, max_length=500)
    latitude: Decimal = Field(..., ge=-90, le=90)
    longitude: Decimal = Field(..., ge=-180, le=180)
    max_distance_km: int = Field(50, ge=1, le=500)
    min_age: int = Field(18, ge=18, le=100)
    max_age: int = Field(99, ge=18, le=100)

    @field_validator("date_of_birth")
    @classmethod
    def must_be_18(cls, v: date) -> date:
        from datetime import date as d
        today = d.today()
        age = today.year - v.year - ((today.month, today.day) < (v.month, v.day))
        if age < 18:
            raise ValueError("Must be at least 18 years old")
        return v

    @field_validator("max_age")
    @classmethod
    def max_gte_min(cls, v: int, info) -> int:  # type: ignore[no-untyped-def]
        min_age = info.data.get("min_age", 18)
        if v < min_age:
            raise ValueError("max_age must be >= min_age")
        return v


class ProfileUpdate(BaseModel):
    """PATCH /api/v1/profiles/me"""
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(None, min_length=1, max_length=100)
    bio: str | None = Field(None, max_length=500)
    latitude: Decimal | None = Field(None, ge=-90, le=90)
    longitude: Decimal | None = Field(None, ge=-180, le=180)
    max_distance_km: int | None = Field(None, ge=1, le=500)
    min_age: int | None = Field(None, ge=18, le=100)
    max_age: int | None = Field(None, ge=18, le=100)
    gender_preference: str | None = Field(None, pattern="^(male|female|everyone)$")


class ProfileResponse(BaseModel):
    """Public profile info."""
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    display_name: str
    date_of_birth: date
    gender: str
    gender_preference: str
    bio: str | None
    latitude: Decimal
    longitude: Decimal
    max_distance_km: int
    min_age: int
    max_age: int
    created_at: datetime
    updated_at: datetime


class PhotoResponse(BaseModel):
    """Photo metadata response (never includes storage path)."""
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    profile_id: uuid.UUID
    content_type: str
    file_size_bytes: int
    display_order: int
    is_primary: bool
    download_url: str | None = None  # Signed URL, set in the route
    created_at: datetime
