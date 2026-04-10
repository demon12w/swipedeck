"""
Report routes.

POST /api/v1/reports — Report a user.
"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainException, ErrorCode, NotFoundError
from app.db.base import get_db
from app.db.models.audit_log import AuditLog
from app.db.models.report import Report
from app.db.models.user import User
from app.domain.auth.dependencies import get_current_user
from app.schemas.moderation import ReportRequest, ReportResponse

router = APIRouter(prefix="/reports", tags=["reports"])


@router.post("", response_model=ReportResponse, status_code=201)
async def create_report(
    body: ReportRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReportResponse:
    """
    Report a user. No auto-action in v1 — just stores for moderation.
    """
    if body.reported_id == current_user.id:
        raise DomainException(
            code=ErrorCode.VALIDATION_ERROR,
            message="Cannot report yourself",
            status_code=400,
        )

    # Check target exists
    target = await db.execute(select(User).where(User.id == body.reported_id))
    if target.scalar_one_or_none() is None:
        raise NotFoundError("User")

    report = Report(
        reporter_id=current_user.id,
        reported_id=body.reported_id,
        reason=body.reason,
        description=body.description,
    )
    db.add(report)

    # Audit log
    db.add(AuditLog(
        actor_id=current_user.id,
        action="report",
        resource=f"user:{body.reported_id}",
        metadata_json={"reason": body.reason},
    ))

    await db.flush()
    return ReportResponse.model_validate(report)
