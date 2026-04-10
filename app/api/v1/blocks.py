"""
Block routes.

POST   /api/v1/blocks         — Block a user
DELETE /api/v1/blocks/{id}    — Unblock a user
GET    /api/v1/blocks         — List blocked users

Block semantics:
- Bidirectional for discovery (neither sees the other)
- Cascade-deactivates existing match
- Hides message threads from both sides (soft hide)
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, DomainException, ErrorCode
from app.db.base import get_db
from app.db.models.audit_log import AuditLog
from app.db.models.block import Block
from app.db.models.match import Match
from app.db.models.user import User
from app.domain.auth.dependencies import get_current_user
from app.schemas.moderation import BlockRequest, BlockResponse

router = APIRouter(prefix="/blocks", tags=["blocks"])


@router.post("", response_model=BlockResponse, status_code=201)
async def block_user(
    body: BlockRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BlockResponse:
    """
    Block a user. Deactivates any existing match.
    """
    if body.blocked_id == current_user.id:
        raise DomainException(
            code=ErrorCode.VALIDATION_ERROR,
            message="Cannot block yourself",
            status_code=400,
        )

    # Check target exists
    target = await db.execute(select(User).where(User.id == body.blocked_id))
    if target.scalar_one_or_none() is None:
        raise NotFoundError("User")

    # Check not already blocked
    existing = await db.execute(
        select(Block).where(
            Block.blocker_id == current_user.id,
            Block.blocked_id == body.blocked_id,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise ConflictError("User already blocked")

    # Create block
    block = Block(blocker_id=current_user.id, blocked_id=body.blocked_id)
    db.add(block)

    # Deactivate any existing match (soft hide)
    low_id = min(current_user.id, body.blocked_id)
    high_id = max(current_user.id, body.blocked_id)
    match_result = await db.execute(
        select(Match).where(
            Match.user_low_id == low_id,
            Match.user_high_id == high_id,
        )
    )
    match = match_result.scalar_one_or_none()
    if match is not None:
        match.is_active = False

    # Audit log
    db.add(AuditLog(
        actor_id=current_user.id,
        action="block",
        resource=f"user:{body.blocked_id}",
    ))

    await db.flush()
    return BlockResponse.model_validate(block)


@router.get("", response_model=list[BlockResponse])
async def list_blocks(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[BlockResponse]:
    """List users blocked by current user."""
    result = await db.execute(
        select(Block)
        .where(Block.blocker_id == current_user.id)
        .order_by(Block.created_at.desc())
    )
    blocks = result.scalars().all()
    return [BlockResponse.model_validate(b) for b in blocks]


@router.delete("/{block_id}", status_code=204)
async def unblock_user(
    block_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Unblock a user. Does NOT reactivate the match."""
    try:
        bid = uuid.UUID(block_id)
    except ValueError:
        raise NotFoundError("Block")

    result = await db.execute(select(Block).where(Block.id == bid))
    block = result.scalar_one_or_none()
    if block is None:
        raise NotFoundError("Block")

    # IDOR: only the blocker can unblock
    if block.blocker_id != current_user.id:
        raise ForbiddenError("Not your block")

    await db.delete(block)
