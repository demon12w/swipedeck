"""
Profile CRUD routes.

POST   /api/v1/profiles          — Create profile for current user
GET    /api/v1/profiles/me       — Get own profile
PATCH  /api/v1/profiles/me       — Update own profile
GET    /api/v1/profiles/{id}     — Get another user's profile (if matched)
"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.db.base import get_db
from app.db.models.profile import Profile
from app.db.models.user import User
from app.domain.auth.dependencies import get_current_user, get_current_verified_user
from app.schemas.profiles import ProfileCreate, ProfileResponse, ProfileUpdate

router = APIRouter(prefix="/profiles", tags=["profiles"])


@router.post("", response_model=ProfileResponse, status_code=201)
async def create_profile(
    body: ProfileCreate,
    current_user: User = Depends(get_current_verified_user),
    db: AsyncSession = Depends(get_db),
) -> ProfileResponse:
    """Create profile for authenticated user. One per user."""
    # Check no existing profile
    existing = await db.execute(
        select(Profile).where(Profile.user_id == current_user.id)
    )
    if existing.scalar_one_or_none() is not None:
        raise ConflictError("Profile already exists")

    profile = Profile(
        user_id=current_user.id,
        **body.model_dump(),
    )
    db.add(profile)
    await db.flush()
    return ProfileResponse.model_validate(profile)


@router.get("/me", response_model=ProfileResponse)
async def get_my_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProfileResponse:
    """Get current user's profile."""
    result = await db.execute(
        select(Profile).where(Profile.user_id == current_user.id)
    )
    profile = result.scalar_one_or_none()
    if profile is None:
        raise NotFoundError("Profile")
    return ProfileResponse.model_validate(profile)


@router.patch("/me", response_model=ProfileResponse)
async def update_my_profile(
    body: ProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProfileResponse:
    """Update current user's profile. Only provided fields are changed."""
    result = await db.execute(
        select(Profile).where(Profile.user_id == current_user.id)
    )
    profile = result.scalar_one_or_none()
    if profile is None:
        raise NotFoundError("Profile")

    update_data = body.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(profile, field, value)

    await db.flush()
    return ProfileResponse.model_validate(profile)


@router.get("/{profile_id}", response_model=ProfileResponse)
async def get_profile(
    profile_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProfileResponse:
    """
    Get another user's profile.
    IDOR protection: In production, should verify caller has a match with
    this user. For now, any authenticated user can view profiles (needed for discovery).
    """
    import uuid as uuid_mod
    try:
        pid = uuid_mod.UUID(profile_id)
    except ValueError:
        raise NotFoundError("Profile")

    result = await db.execute(select(Profile).where(Profile.id == pid))
    profile = result.scalar_one_or_none()
    if profile is None:
        raise NotFoundError("Profile")
    return ProfileResponse.model_validate(profile)
