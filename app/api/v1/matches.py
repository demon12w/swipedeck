"""
Match routes.

GET /api/v1/matches          — List user's matches
GET /api/v1/matches/{id}     — Get specific match (IDOR-protected)
"""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError
from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.db.models.match import Match
from app.db.models.profile import Profile
from app.db.models.user import User
from app.domain.auth.dependencies import get_current_user
from app.domain.matching.service import MatchingService
from app.schemas.discovery import MatchResponse

router = APIRouter(prefix="/matches", tags=["matches"])


def _build_match_response(match: Match, current_user_id: uuid.UUID) -> MatchResponse:
    """Build response with the OTHER user's ID computed."""
    other_id = match.user_high_id if match.user_low_id == current_user_id else match.user_low_id
    return MatchResponse(
        id=match.id,
        user_low_id=match.user_low_id,
        user_high_id=match.user_high_id,
        other_user_id=other_id,
        is_active=match.is_active,
        created_at=match.created_at,
    )


@router.get("", response_model=list[MatchResponse])
async def list_matches(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[MatchResponse]:
    """List current user's active matches, newest first."""
    service = MatchingService(db, settings)
    matches = await service.get_user_matches(
        user_id=current_user.id,
        limit=limit,
        offset=offset,
    )
    return [_build_match_response(m, current_user.id) for m in matches]


@router.get("/{match_id}", response_model=MatchResponse)
async def get_match(
    match_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MatchResponse:
    """
    Get a specific match.
    IDOR: verifies caller is one of the two users in the match.
    """
    try:
        mid = uuid.UUID(match_id)
    except ValueError:
        raise NotFoundError("Match")

    result = await db.execute(select(Match).where(Match.id == mid))
    match = result.scalar_one_or_none()
    if match is None:
        raise NotFoundError("Match")

    # IDOR check: caller must be part of the match
    # Ref: OWASP A01 Broken Access Control
    # https://owasp.org/Top10/A01_2021-Broken_Access_Control/
    if current_user.id not in (match.user_low_id, match.user_high_id):
        raise ForbiddenError("Not your match")

    return _build_match_response(match, current_user.id)
