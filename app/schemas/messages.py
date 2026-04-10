"""
Message request/response schemas.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class MessageCreate(BaseModel):
    """POST /api/v1/matches/{match_id}/messages"""
    model_config = ConfigDict(extra="forbid")

    content: str = Field(..., min_length=1, max_length=2000)


class MessageResponse(BaseModel):
    """A single message in a match conversation."""
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    match_id: uuid.UUID
    sender_id: uuid.UUID
    content: str
    read_at: datetime | None
    created_at: datetime


class ReadReceiptRequest(BaseModel):
    """PATCH /api/v1/matches/{match_id}/messages/{message_id}/read"""
    model_config = ConfigDict(extra="forbid")
    # No fields needed — the act of calling the endpoint marks it as read
