"""
Import all models so SQLAlchemy and Alembic can discover them.
Every new model must be imported here.
"""

from app.db.models.user import User
from app.db.models.revoked_token import RevokedToken
from app.db.models.audit_log import AuditLog
from app.db.models.rate_limit_event import RateLimitEvent
from app.db.models.profile import Profile
from app.db.models.photo import Photo
from app.db.models.swipe import Swipe
from app.db.models.match import Match
from app.db.models.message import Message
from app.db.models.block import Block
from app.db.models.report import Report

__all__ = [
    "User",
    "RevokedToken",
    "AuditLog",
    "RateLimitEvent",
    "Profile",
    "Photo",
    "Swipe",
    "Match",
    "Message",
    "Block",
    "Report",
]
