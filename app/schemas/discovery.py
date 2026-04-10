"""
Discovery, swipe, and match schemas.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class CandidateResponse(BaseModel):
    """A discovery candidate shown in the swipe feed."""
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    display_name: str
    date_of_birth: date
    gender: str
    bio: str | None
    distance_km: float  # Computed via Haversine
    primary_photo_url: str | None = None


class SwipeRequest(BaseModel):
    """POST /api/v1/swipes"""
    model_config = ConfigDict(extra="forbid")

    swipee_id: uuid.UUID
    swipe_type: str = Field(..., pattern="^(LIKE|PASS|SUPER_LIKE)$")


class SwipeResponse(BaseModel):
    """Response after swiping."""
    swipe_id: uuid.UUID
    swipe_type: str
    is_match: bool
    match_id: uuid.UUID | None = None


class MatchResponse(BaseModel):
    """A match between two users."""
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_low_id: uuid.UUID
    user_high_id: uuid.UUID
    other_user_id: uuid.UUID  # Computed: the OTHER user in the match
    other_user_display_name: str | None = None
    is_active: bool
    created_at: datetime
