"""
Messaging routes — scoped to matches.

POST  /api/v1/matches/{match_id}/messages                    — Send message
GET   /api/v1/matches/{match_id}/messages?after={cursor}     — Get messages (cursor pagination)
PATCH /api/v1/matches/{match_id}/messages/{msg_id}/read      — Mark as read
"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError
from app.db.base import get_db
from app.db.models.match import Match
from app.db.models.message import Message
from app.db.models.user import User
from app.domain.auth.dependencies import get_current_user
from app.schemas.messages import MessageCreate, MessageResponse

router = APIRouter(prefix="/matches/{match_id}/messages", tags=["messages"])


async def _verify_match_membership(
    match_id: str, user: User, db: AsyncSession
) -> Match:
    """
    Verify user is part of the match. IDOR protection.
    Ref: OWASP A01 — https://owasp.org/Top10/A01_2021-Broken_Access_Control/
    """
    try:
        mid = uuid.UUID(match_id)
    except ValueError:
        raise NotFoundError("Match")

    result = await db.execute(select(Match).where(Match.id == mid))
    match = result.scalar_one_or_none()

    if match is None:
        raise NotFoundError("Match")
    if user.id not in (match.user_low_id, match.user_high_id):
        raise ForbiddenError("Not your match")
    if not match.is_active:
        raise ForbiddenError("Match is no longer active")

    return match


@router.post("", response_model=MessageResponse, status_code=201)
async def send_message(
    match_id: str,
    body: MessageCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """
    Send a text message in a match conversation.
    Only the two matched users can send messages.
    """
    match = await _verify_match_membership(match_id, current_user, db)

    message = Message(
        match_id=match.id,
        sender_id=current_user.id,
        content=body.content,
    )
    db.add(message)
    await db.flush()

    return MessageResponse.model_validate(message)


@router.get("", response_model=list[MessageResponse])
async def get_messages(
    match_id: str,
    after: str | None = Query(None, description="Cursor: message ID to start after"),
    limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[MessageResponse]:
    """
    Get messages in a match, with cursor-based pagination.

    Cursor pagination (vs offset):
    - Stable under concurrent inserts (offset pagination skips/duplicates rows)
    - Uses the index on (match_id, created_at) efficiently
    - Client sends `after=<last_message_id>` to get next page

    Ref: https://use-the-index-luke.com/no-offset
    """
    match = await _verify_match_membership(match_id, current_user, db)

    query = select(Message).where(Message.match_id == match.id)

    if after:
        try:
            after_id = uuid.UUID(after)
        except ValueError:
            raise NotFoundError("Invalid cursor")

        # Get the created_at of the cursor message
        cursor_msg = await db.execute(
            select(Message.created_at).where(Message.id == after_id)
        )
        cursor_time = cursor_msg.scalar_one_or_none()
        if cursor_time is not None:
            query = query.where(Message.created_at > cursor_time)

    query = query.order_by(Message.created_at.asc()).limit(limit)

    result = await db.execute(query)
    messages = result.scalars().all()

    return [MessageResponse.model_validate(m) for m in messages]


@router.patch("/{message_id}/read", response_model=MessageResponse)
async def mark_as_read(
    match_id: str,
    message_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """
    Mark a message as read. Only the recipient (not sender) can mark it.
    Sets read_at timestamp for read receipt.
    """
    match = await _verify_match_membership(match_id, current_user, db)

    try:
        msg_id = uuid.UUID(message_id)
    except ValueError:
        raise NotFoundError("Message")

    result = await db.execute(
        select(Message).where(
            Message.id == msg_id,
            Message.match_id == match.id,
        )
    )
    message = result.scalar_one_or_none()
    if message is None:
        raise NotFoundError("Message")

    # Only recipient can mark as read
    if message.sender_id == current_user.id:
        raise ForbiddenError("Cannot mark your own message as read")

    if message.read_at is None:
        message.read_at = datetime.now(UTC)
        await db.flush()

    return MessageResponse.model_validate(message)
