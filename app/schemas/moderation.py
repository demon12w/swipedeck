"""
Block and report schemas.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class BlockRequest(BaseModel):
    """POST /api/v1/blocks"""
    model_config = ConfigDict(extra="forbid")

    blocked_id: uuid.UUID


class BlockResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    blocker_id: uuid.UUID
    blocked_id: uuid.UUID
    created_at: datetime


class ReportRequest(BaseModel):
    """POST /api/v1/reports"""
    model_config = ConfigDict(extra="forbid")

    reported_id: uuid.UUID
    reason: str = Field(
        ...,
        pattern="^(SPAM|HARASSMENT|FAKE_PROFILE|INAPPROPRIATE_CONTENT|UNDERAGE|SCAM|OTHER)$",
    )
    description: str | None = Field(None, max_length=1000)


class ReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    reason: str
    status: str
    created_at: datetime
