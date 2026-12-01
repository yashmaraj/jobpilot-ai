"""Dashboard overview metrics, aggregations, and filterable Application History service."""

from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import ApplicationStatus, MatchCategory
from app.models.job import Application, DiscoveredJob, JobMatch, SearchRun
from app.models.resume import Resume


def get_dashboard_overview(db: Session, *, user_id: str) -> dict:
    """Compute real-time KPI counts and breakdowns strictly scoped to the user."""
    jobs = list(db.scalars(select(DiscoveredJob).where(DiscoveredJob.user_id == user_id)).all())
    apps = list(db.scalars(select(Application).where(Application.user_id == user_id)).all())

    eligible_match_count = (
        db.scalar(
            select(func.count(JobMatch.id)).where(
                JobMatch.user_id == user_id,
                JobMatch.eligibility_passed.is_(True),
                JobMatch.match_category != MatchCategory.NOT_SUITABLE.value,
            )
        )
        or 0
    )

    duplicates_skipped = (
        db.scalar(
            select(func.coalesce(func.sum(SearchRun.total_duplicates_skipped), 0)).where(
                SearchRun.user_id == user_id
            )
        )
        or 0
    )

    pending_statuses = {
        ApplicationStatus.DISCOVERED.value,
        ApplicationStatus.MATCHED.value,
        ApplicationStatus.READY_TO_APPLY.value,
        ApplicationStatus.AWAITING_USER_APPROVAL.value,
    }

    by_location = dict(Counter(j.location for j in jobs if j.location).most_common(10))
    by_work_mode = dict(Counter(j.work_mode for j in jobs if j.work_mode))
    by_role = dict(Counter(j.job_title for j in jobs if j.job_title).most_common(10))
    by_portal = dict(Counter(j.portal_key for j in jobs if j.portal_key))

    return {
        "total_jobs_discovered": len(jobs),
        "total_matching_jobs": int(eligible_match_count),
        "total_applications_submitted": sum(
            1 for a in apps if a.status == ApplicationStatus.SUBMITTED.value
        ),
        "applications_pending": sum(1 for a in apps if a.status in pending_statuses),
        "applications_requiring_input": sum(
            1 for a in apps if a.status == ApplicationStatus.MISSING_INFORMATION.value
        ),
        "applications_failed": sum(
            1 for a in apps if a.status == ApplicationStatus.SUBMISSION_FAILED.value
        ),
        "duplicate_jobs_skipped": int(duplicates_skipped),
        "jobs_by_location": by_location,
        "jobs_by_work_mode": by_work_mode,
        "jobs_by_role": by_role,
        "jobs_by_portal": by_portal,
    }


def list_application_history(
    db: Session,
    *,
    user_id: str,
    company: str | None = None,
    role: str | None = None,
    location: str | None = None,
    portal: str | None = None,
    status: str | None = None,
    min_score: float | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> list[tuple[Application, str | None]]:
    """Filterable Application History joined with Resume title."""
    stmt = (
        select(Application, Resume.title)
        .outerjoin(Resume, Application.resume_id == Resume.id)
        .where(Application.user_id == user_id)
    )
    if company:
        stmt = stmt.where(Application.company_name.ilike(f"%{company.strip()}%"))
    if role:
        stmt = stmt.where(Application.job_title.ilike(f"%{role.strip()}%"))
    if location:
        stmt = stmt.where(Application.location.ilike(f"%{location.strip()}%"))
    if portal:
        stmt = stmt.where(Application.portal_key == portal.strip())
    if status:
        stmt = stmt.where(Application.status == status.strip())
    if min_score is not None:
        stmt = stmt.where(Application.match_score >= min_score)
    if date_from is not None:
        df = date_from if date_from.tzinfo else date_from.replace(tzinfo=timezone.utc)
        stmt = stmt.where(Application.created_at >= df)
    if date_to is not None:
        dt = date_to if date_to.tzinfo else date_to.replace(tzinfo=timezone.utc)
        stmt = stmt.where(Application.created_at <= dt)

    stmt = stmt.order_by(Application.updated_at.desc())
    return list(db.execute(stmt).all())
