"""Cross-portal duplicate application detection and activity logging service."""

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import ApplicationStatus, SUCCESSFUL_APPLIED_STATUSES
from app.models.job import Application, DiscoveredJob
from app.models.user import ActivityLog


@dataclass
class DuplicateCheckResult:
    duplicate_status: str  # unique | already_applied | review_required | retryable_failed | pending_existing
    review_required: bool
    matched_application: Application | None = None
    reason: str = ""


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _title_tokens(title: str) -> set[str]:
    stop = {"the", "and", "or", "for", "with", "at", "in", "of", "a", "an", "ii", "iii"}
    return {t for t in _norm(title).split() if len(t) > 1 and t not in stop}


def _title_similarity(a: str, b: str) -> float:
    ta = _title_tokens(a)
    tb = _title_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def record_activity(
    db: Session,
    *,
    user_id: str,
    activity_type: str,
    description: str,
) -> ActivityLog:
    row = ActivityLog(
        user_id=user_id,
        activity_type=activity_type,
        activity_description=description[:500],
    )
    db.add(row)
    return row


def evaluate_duplicate_against_history(
    *,
    company_name: str,
    job_title: str,
    job_url: str,
    dedupe_hash: str,
    external_job_id: str | None,
    portal_key: str,
    existing_apps: list[Application],
) -> DuplicateCheckResult:
    """Compare a candidate vacancy against a user's entire application history across portals."""
    norm_comp = _norm(company_name)
    norm_title = _norm(job_title)
    norm_url = (job_url or "").strip().lower().rstrip("/")

    for app in existing_apps:
        app_comp = _norm(app.company_name)
        app_title = _norm(app.job_title)
        app_url = (app.job_url or "").strip().lower().rstrip("/")

        exact_match = (
            app.job_dedupe_hash == dedupe_hash
            or (norm_url and app_url and norm_url == app_url)
            or (norm_comp and app_comp == norm_comp and norm_title == app_title)
        )
        if exact_match:
            if app.status in SUCCESSFUL_APPLIED_STATUSES or app.status == ApplicationStatus.ALREADY_APPLIED.value:
                return DuplicateCheckResult(
                    duplicate_status="already_applied",
                    review_required=False,
                    matched_application=app,
                    reason=f"Already applied to {app.company_name} — {app.job_title} ({app.portal_key}).",
                )
            if app.status in {ApplicationStatus.FAILED.value, ApplicationStatus.SUBMISSION_FAILED.value}:
                return DuplicateCheckResult(
                    duplicate_status="retryable_failed",
                    review_required=False,
                    matched_application=app,
                    reason="Previous attempt failed; eligible for retry.",
                )
            return DuplicateCheckResult(
                duplicate_status="pending_existing",
                review_required=False,
                matched_application=app,
                reason=f"Existing application in status '{app.status}'.",
            )

    # Check uncertain fuzzy matches at the SAME company (never block genuinely different roles)
    for app in existing_apps:
        if _norm(app.company_name) == norm_comp and norm_comp:
            sim = _title_similarity(job_title, app.job_title)
            if sim >= 0.72 and _norm(app.job_title) != norm_title:
                return DuplicateCheckResult(
                    duplicate_status="review_required",
                    review_required=True,
                    matched_application=app,
                    reason=f"Similar role '{app.job_title}' at {app.company_name} found in history ({int(sim*100)}% title overlap).",
                )

    return DuplicateCheckResult(duplicate_status="unique", review_required=False)


def refresh_duplicate_flags_for_user(db: Session, *, user_id: str) -> None:
    """Re-evaluate duplicate/Already Applied flags on all discovered jobs for a user."""
    apps = list(db.scalars(select(Application).where(Application.user_id == user_id)).all())
    jobs = list(db.scalars(select(DiscoveredJob).where(DiscoveredJob.user_id == user_id)).all())
    for job in jobs:
        res = evaluate_duplicate_against_history(
            company_name=job.company_name,
            job_title=job.job_title,
            job_url=job.job_url,
            dedupe_hash=job.dedupe_hash,
            external_job_id=job.external_job_id,
            portal_key=job.portal_key,
            existing_apps=apps,
        )
        job.duplicate_status = res.duplicate_status
        job.duplicate_review_required = res.review_required
        if res.duplicate_status == "already_applied":
            job.selected_for_apply = False
    db.flush()
