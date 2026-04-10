"""
Audit log — append-only table for every state-changing action.

The app DB role (swipedeck_app) should have INSERT-only on this table.
No UPDATE, no DELETE. Enforced at DB role level in migration.

actor_id uses ON DELETE SET NULL — when a user is deleted, their audit
entries remain with actor_id=NULL (dangling FK is intentional for
compliance/moderation forensics).
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, Text, func, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Who performed the action (NULL if user was deleted)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    # What happened: "signup", "login", "password_change", "block", "report",
    # "match_created", "account_deleted", etc.
    action: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    # What was acted upon: "user:{id}", "match:{id}", etc.
    resource: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    # Extra context (optional, structured)
    metadata_json: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True
    )
    # Request context for forensics
    ip_address: Mapped[str | None] = mapped_column(
        String(45), nullable=True  # IPv6 max length
    )
    user_agent: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_audit_log_actor_id", "actor_id"),
        Index("ix_audit_log_action", "action"),
        Index("ix_audit_log_created_at", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<AuditLog {self.action} by={self.actor_id}>"
