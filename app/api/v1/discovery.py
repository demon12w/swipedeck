"""
Discovery feed route.

GET /api/v1/discovery/feed — Get next batch of candidates to swipe on.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import DomainException, ErrorCode
from app.db.base import get_db
from app.db.models.profile import Profile
from app.db.models.user import User
from app.domain.auth.dependencies import get_current_verified_user
from app.domain.discovery.service import get_candidates
from app.schemas.discovery import CandidateResponse

router = APIRouter(prefix="/discovery", tags=["discovery"])


@router.get("/feed", response_model=list[CandidateResponse])
async def get_feed(
    limit: int = Query(20, ge=1, le=50),
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[CandidateResponse]:
    """
    Get next batch of candidate profiles for swiping.

    Filters: gender preference, age range, distance (Haversine), not swiped,
    not blocked. Ordered by distance ASC (closest first).
    """
    # Get user's profile
    result = await db.execute(
        select(Profile).where(Profile.user_id == current_user.id)
    )
    profile = result.scalar_one_or_none()
    if profile is None:
        raise DomainException(
            code=ErrorCode.PROFILE_INCOMPLETE,
            message="Create a profile before using discovery",
            status_code=400,
        )

    candidates = await get_candidates(
        db=db,
        user_id=str(current_user.id),
        user_profile=profile,
        limit=limit,
    )

    return [CandidateResponse(**c) for c in candidates]
