"""
Swipe routes.

POST /api/v1/swipes — Create a swipe (LIKE, PASS, SUPER_LIKE).
                      Returns match info if mutual like detected.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.db.models.user import User
from app.domain.auth.dependencies import get_current_verified_user
from app.domain.matching.service import MatchingService
from app.schemas.discovery import SwipeRequest, SwipeResponse

router = APIRouter(prefix="/swipes", tags=["swipes"])


@router.post("", response_model=SwipeResponse, status_code=201)
async def create_swipe(
    body: SwipeRequest,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SwipeResponse:
    """
    Swipe on a user. If mutual LIKE/SUPER_LIKE, a match is created atomically.

    Daily limits enforced:
    - 100 total swipes per 24h rolling window
    - 1 SUPER_LIKE per 24h rolling window
    """
    service = MatchingService(db, settings)
    result = await service.process_swipe(
        swiper_id=current_user.id,
        swipee_id=body.swipee_id,
        swipe_type=body.swipe_type,
    )
    return SwipeResponse(**result)
