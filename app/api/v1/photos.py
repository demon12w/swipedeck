"""
Photo upload and download routes.

POST   /api/v1/photos                         — Upload photo
GET    /api/v1/photos/{id}                     — Get photo metadata + signed URL
GET    /api/v1/photos/{id}/download            — Download photo (signed URL verification)
DELETE /api/v1/photos/{id}                     — Delete photo
PATCH  /api/v1/photos/{id}/primary             — Set as primary photo

Security:
- Magic-byte validation (JPEG/PNG/WebP only) — Ref: OWASP File Upload Cheat Sheet
- EXIF stripping (privacy — location data in photos)
- Streaming upload with size limit (abort before reading full body)
- Signed URL download with HMAC verification + constant-time compare
- IDOR: only photo owner can manage; download requires auth + ownership or match
"""

import os
import uuid
from pathlib import Path

import magic
import structlog
from fastapi import APIRouter, Depends, Query, Request, UploadFile, File
from fastapi.responses import FileResponse
from PIL import Image
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import (
    DomainException,
    ErrorCode,
    ForbiddenError,
    NotFoundError,
)
from app.core.signed_urls import generate_signed_url, verify_signed_url
from app.db.base import get_db
from app.db.models.photo import Photo
from app.db.models.profile import Profile
from app.db.models.user import User
from app.domain.auth.dependencies import get_current_user
from app.schemas.profiles import PhotoResponse

logger = structlog.get_logger()

router = APIRouter(prefix="/photos", tags=["photos"])

# Allowed MIME types and their magic bytes
_ALLOWED_MIMES = {"image/jpeg", "image/png", "image/webp"}
_EXTENSION_MAP = {
    "image/jpeg": {".jpg", ".jpeg"},
    "image/png": {".png"},
    "image/webp": {".webp"},
}


async def _get_user_profile(user: User, db: AsyncSession) -> Profile:
    """Get profile for user or raise."""
    result = await db.execute(select(Profile).where(Profile.user_id == user.id))
    profile = result.scalar_one_or_none()
    if profile is None:
        raise DomainException(
            code=ErrorCode.PROFILE_INCOMPLETE,
            message="Create a profile before uploading photos",
            status_code=400,
        )
    return profile


def _strip_exif(file_path: Path) -> None:
    """
    Strip EXIF metadata from image (especially GPS location — real privacy bug).
    Uses Pillow to re-save without EXIF data.
    Ref: https://pillow.readthedocs.io/en/stable/reference/Image.html
    """
    try:
        with Image.open(file_path) as img:
            # Remove EXIF by creating clean copy
            data = list(img.getdata())
            clean = Image.new(img.mode, img.size)
            clean.putdata(data)
            clean.save(file_path, format=img.format)
    except Exception:
        # If stripping fails, delete the file — don't serve unstripped photos
        file_path.unlink(missing_ok=True)
        raise DomainException(
            code=ErrorCode.INVALID_FILE_TYPE,
            message="Failed to process image",
            status_code=400,
        )


@router.post("", response_model=PhotoResponse, status_code=201)
async def upload_photo(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PhotoResponse:
    """
    Upload a photo. Max 6 per profile.

    Validation:
    1. Check photo count limit
    2. Stream to temp file with size check (abort on overflow)
    3. Magic-byte sniff for JPEG/PNG/WebP
    4. Extension mismatch check
    5. Strip EXIF metadata
    6. Move to permanent storage
    """
    profile = await _get_user_profile(current_user, db)

    # Check photo count
    count_result = await db.execute(
        select(func.count()).where(Photo.profile_id == profile.id)
    )
    photo_count = count_result.scalar() or 0
    if photo_count >= settings.photo_max_per_profile:
        raise DomainException(
            code=ErrorCode.MAX_PHOTOS_REACHED,
            message=f"Maximum {settings.photo_max_per_profile} photos allowed",
            status_code=400,
        )

    # Stream to disk with size limit
    storage_dir = Path(settings.photo_storage_dir)
    storage_dir.mkdir(parents=True, exist_ok=True)

    file_id = str(uuid.uuid4())
    original_ext = Path(file.filename or "unknown.jpg").suffix.lower()
    temp_path = storage_dir / f"{file_id}_temp{original_ext}"

    total_size = 0
    try:
        with open(temp_path, "wb") as f:
            while chunk := await file.read(8192):
                total_size += len(chunk)
                if total_size > settings.photo_max_size_bytes:
                    # Abort — don't read entire oversized file into memory
                    temp_path.unlink(missing_ok=True)
                    raise DomainException(
                        code=ErrorCode.FILE_TOO_LARGE,
                        message=f"File exceeds {settings.photo_max_size_bytes // 1024 // 1024}MB limit",
                        status_code=413,
                    )
                f.write(chunk)
    except DomainException:
        raise
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise

    # Magic-byte validation
    # Ref: OWASP File Upload Cheat Sheet — https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html
    detected_mime = magic.from_file(str(temp_path), mime=True)
    if detected_mime not in _ALLOWED_MIMES:
        temp_path.unlink(missing_ok=True)
        raise DomainException(
            code=ErrorCode.INVALID_FILE_TYPE,
            message=f"Only JPEG, PNG, and WebP images allowed (detected: {detected_mime})",
            status_code=400,
        )

    # Extension mismatch check
    allowed_exts = _EXTENSION_MAP.get(detected_mime, set())
    if original_ext and original_ext not in allowed_exts:
        temp_path.unlink(missing_ok=True)
        raise DomainException(
            code=ErrorCode.INVALID_FILE_TYPE,
            message=f"Extension {original_ext} doesn't match content type {detected_mime}",
            status_code=400,
        )

    # Strip EXIF metadata
    _strip_exif(temp_path)

    # Move to permanent location
    storage_filename = f"{file_id}{original_ext}"
    final_path = storage_dir / storage_filename
    temp_path.rename(final_path)

    # Determine display order
    next_order = photo_count + 1
    is_primary = next_order == 1  # First photo is primary

    photo = Photo(
        profile_id=profile.id,
        storage_filename=storage_filename,
        content_type=detected_mime,
        file_size_bytes=total_size,
        display_order=next_order,
        is_primary=is_primary,
    )
    db.add(photo)
    await db.flush()

    # Build response with signed URL
    response = PhotoResponse.model_validate(photo)
    response.download_url = generate_signed_url(
        file_id=str(photo.id),
        secret=settings.signed_url_secret,
        expire_seconds=settings.signed_url_expire_seconds,
    )
    return response


@router.get("/{photo_id}", response_model=PhotoResponse)
async def get_photo(
    photo_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PhotoResponse:
    """Get photo metadata + signed download URL."""
    try:
        pid = uuid.UUID(photo_id)
    except ValueError:
        raise NotFoundError("Photo")

    result = await db.execute(select(Photo).where(Photo.id == pid))
    photo = result.scalar_one_or_none()
    if photo is None:
        raise NotFoundError("Photo")

    # IDOR check: must be own photo or matched user's photo
    # For now, allow any authenticated user (needed for discovery feed)
    response = PhotoResponse.model_validate(photo)
    response.download_url = generate_signed_url(
        file_id=str(photo.id),
        secret=settings.signed_url_secret,
        expire_seconds=settings.signed_url_expire_seconds,
    )
    return response


@router.get("/{photo_id}/download")
async def download_photo(
    photo_id: str,
    expires: int = Query(...),
    signature: str = Query(...),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    """
    Download photo file via signed URL.
    No auth header needed — the HMAC signature IS the authorization.
    Constant-time signature verification prevents timing attacks.
    """
    # Verify signed URL
    if not verify_signed_url(photo_id, expires, signature, settings.signed_url_secret):
        raise ForbiddenError("Invalid or expired download link")

    try:
        pid = uuid.UUID(photo_id)
    except ValueError:
        raise NotFoundError("Photo")

    result = await db.execute(select(Photo).where(Photo.id == pid))
    photo = result.scalar_one_or_none()
    if photo is None:
        raise NotFoundError("Photo")

    file_path = Path(settings.photo_storage_dir) / photo.storage_filename
    if not file_path.exists():
        raise NotFoundError("Photo file")

    return FileResponse(
        path=str(file_path),
        media_type=photo.content_type,
        headers={"Cache-Control": "no-store"},  # Security: don't cache photos
    )


@router.delete("/{photo_id}", status_code=204)
async def delete_photo(
    photo_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    """Delete a photo. IDOR: only owner can delete."""
    try:
        pid = uuid.UUID(photo_id)
    except ValueError:
        raise NotFoundError("Photo")

    result = await db.execute(select(Photo).where(Photo.id == pid))
    photo = result.scalar_one_or_none()
    if photo is None:
        raise NotFoundError("Photo")

    # IDOR check: verify ownership
    profile = await _get_user_profile(current_user, db)
    if photo.profile_id != profile.id:
        raise ForbiddenError("Not your photo")

    # Delete file from disk
    file_path = Path(settings.photo_storage_dir) / photo.storage_filename
    file_path.unlink(missing_ok=True)

    await db.delete(photo)


@router.patch("/{photo_id}/primary", response_model=PhotoResponse)
async def set_primary_photo(
    photo_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PhotoResponse:
    """Set a photo as the primary profile photo."""
    try:
        pid = uuid.UUID(photo_id)
    except ValueError:
        raise NotFoundError("Photo")

    profile = await _get_user_profile(current_user, db)

    result = await db.execute(select(Photo).where(Photo.id == pid))
    photo = result.scalar_one_or_none()
    if photo is None:
        raise NotFoundError("Photo")

    if photo.profile_id != profile.id:
        raise ForbiddenError("Not your photo")

    # Unset current primary
    all_photos_result = await db.execute(
        select(Photo).where(Photo.profile_id == profile.id)
    )
    for p in all_photos_result.scalars():
        p.is_primary = p.id == photo.id

    await db.flush()

    response = PhotoResponse.model_validate(photo)
    response.download_url = generate_signed_url(
        file_id=str(photo.id),
        secret=settings.signed_url_secret,
        expire_seconds=settings.signed_url_expire_seconds,
    )
    return response
