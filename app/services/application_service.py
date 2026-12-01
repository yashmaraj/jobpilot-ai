"""Application autofill orchestration, verification, approval, and 1-button AI workflow."""

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.automation.autofill_engine import (
    AutofillPlan,
    build_autofill_plan,
    fetch_and_inspect_application_page,
    submit_verified_application,
)
from app.automation.form_inspector import FormFieldSpec, default_ats_form_fields
from app.core.config import get_settings
from app.core.enums import ApplicationStatus
from app.models.job import Application, DiscoveredJob
from app.models.portal import PortalConfig
from app.models.resume import CandidateProfile, Resume
from app.models.user import AutomationSettings, User
from app.services.auth_service import record_audit_log
from app.services.matching_service import run_job_matching_for_user
from app.services.missing_info_service import create_missing_info_requests, get_saved_answers_map
from app.services.profile_service import get_or_create_automation_settings
from app.services.search_service import execute_job_search


def _count_submitted_today(db: Session, *, user_id: str) -> int:
    start_of_day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    count = db.scalar(
        select(func.count(Application.id)).where(
            Application.user_id == user_id,
            Application.status == ApplicationStatus.SUBMITTED.value,
            Application.applied_at >= start_of_day,
        )
    )
    return int(count or 0)


def _load_profile_dict(db: Session, *, user: User, resume_id: str | None) -> tuple[dict, str | None]:
    profile = None
    if resume_id:
        profile = db.scalar(
            select(CandidateProfile).where(
                CandidateProfile.user_id == user.id,
                CandidateProfile.resume_id == resume_id,
            )
        )
    if profile is None:
        profile = db.scalar(
            select(CandidateProfile)
            .where(CandidateProfile.user_id == user.id)
            .order_by(CandidateProfile.updated_at.desc())
        )
    resume = None
    if resume_id:
        resume = db.scalar(select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id))
    if resume is None:
        resume = db.scalar(
            select(Resume)
            .where(Resume.user_id == user.id)
            .order_by(Resume.is_primary.desc(), Resume.created_at.desc())
        )

    profile_dict = {
        "full_name": (profile.full_name if profile else None) or user.full_name,
        "email": (profile.email if profile else None) or user.email,
        "phone": profile.phone if profile else None,
        "location": profile.location if profile else None,
        "total_experience_years": profile.total_experience_years if profile else 0.0,
        "education": profile.education_json if profile else [],
        "skills": profile.skills_json if profile else [],
        "links": profile.links_json if profile else {},
    }
    return profile_dict, (resume.file_path if resume else None)


def _prepare_autofill_for_application(
    db: Session,
    *,
    user: User,
    app_row: Application,
    inspect_live_page: bool = False,
) -> tuple[AutofillPlan, str | None, bool, str | None]:
    """Inspect form, map verified data, and check portal auto-apply permissions."""
    portal_cfg = db.scalar(
        select(PortalConfig).where(PortalConfig.portal_key == app_row.portal_key)
    )
    supports_auto = bool(portal_cfg and portal_cfg.supports_auto_apply)

    fields: list[FormFieldSpec] | None = None
    form_action: str | None = None
    block_reason: str | None = None

    if inspect_live_page and supports_auto and app_row.apply_url.startswith(("http://", "https://")):
        fields, form_action, block_reason = fetch_and_inspect_application_page(app_row.apply_url)

    if fields is None:
        fields = default_ats_form_fields()

    profile_dict, resume_path = _load_profile_dict(db, user=user, resume_id=app_row.resume_id)
    saved_answers = get_saved_answers_map(db, user_id=user.id)
    plan = build_autofill_plan(
        fields=fields,
        profile_data=profile_dict,
        saved_answers=saved_answers,
        resume_file_path=resume_path,
        company_name=app_row.company_name,
        job_title=app_row.job_title,
    )
    return plan, form_action, supports_auto, block_reason


def process_application_pipeline(
    db: Session,
    *,
    user: User,
    app_row: Application,
    settings_row: AutomationSettings,
    inspect_live_page: bool = False,
    force_approved: bool = False,
) -> Application:
    """Validate, autofill, pause on missing info/approval, or submit & verify an application."""
    if app_row.status == ApplicationStatus.SUBMITTED.value:
        return app_row

    if app_row.match_score < settings_row.min_match_score_to_apply and not force_approved:
        return app_row

    job = db.scalar(select(DiscoveredJob).where(DiscoveredJob.id == app_row.job_id))
    if job is not None and not job.is_active:
        app_row.status = ApplicationStatus.CLOSED.value
        db.commit()
        db.refresh(app_row)
        return app_row

    plan, form_action, supports_auto, block_reason = _prepare_autofill_for_application(
        db,
        user=user,
        app_row=app_row,
        inspect_live_page=inspect_live_page,
    )

    if block_reason:
        app_row.status = ApplicationStatus.AWAITING_USER_APPROVAL.value
        app_row.error_message = block_reason
        app_row.submission_log_json = [*(app_row.submission_log_json or []), block_reason]
        db.commit()
        db.refresh(app_row)
        return app_row

    if plan.missing_questions:
        create_missing_info_requests(
            db,
            user_id=user.id,
            application=app_row,
            questions=[
                {
                    "field_key": q.field_key,
                    "question_text": q.question_text,
                    "field_type": q.field_type,
                    "options": q.options,
                    "reason_needed": q.reason_needed,
                    "is_sensitive": q.is_sensitive,
                }
                for q in plan.missing_questions
            ],
        )
        app_row.error_message = None
        db.commit()
        db.refresh(app_row)
        return app_row

    if plan.validation_errors:
        app_row.status = ApplicationStatus.SUBMISSION_FAILED.value
        app_row.error_message = "; ".join(plan.validation_errors)
        db.commit()
        db.refresh(app_row)
        return app_row

    # Respect user approval gate & portal capability restrictions
    if not supports_auto:
        app_row.status = ApplicationStatus.AWAITING_USER_APPROVAL.value
        app_row.automation_mode = "manual"
        app_row.error_message = "Portal requires manual user review/submission on the official page."
        app_row.submission_log_json = [
            *(app_row.submission_log_json or []),
            "Prepared verified profile answers; manual submit required by portal policy.",
        ]
        db.commit()
        db.refresh(app_row)
        return app_row

    if (settings_row.require_approval_before_submit or not settings_row.auto_submit_enabled) and not force_approved:
        app_row.status = ApplicationStatus.AWAITING_USER_APPROVAL.value
        app_row.automation_mode = "assisted"
        app_row.error_message = None
        app_row.submission_log_json = [
            *(app_row.submission_log_json or []),
            f"Autofill ready ({len(plan.filled_values)} fields populated); awaiting user approval.",
        ]
        db.commit()
        db.refresh(app_row)
        return app_row

    # Enforce daily application limit
    if _count_submitted_today(db, user_id=user.id) >= settings_row.max_applications_per_day:
        app_row.status = ApplicationStatus.READY_TO_APPLY.value
        app_row.error_message = (
            f"Daily application limit ({settings_row.max_applications_per_day}/day) reached."
        )
        db.commit()
        db.refresh(app_row)
        return app_row

    app_settings = get_settings()
    result = submit_verified_application(
        apply_url=app_row.apply_url,
        form_action=form_action,
        plan=plan,
        supports_auto_apply=supports_auto,
        screenshot_dir=app_settings.screenshots_dir / user.id / app_row.id,
    )

    if result.submitted and result.confirmation_reference:
        app_row.status = ApplicationStatus.SUBMITTED.value
        app_row.applied_at = datetime.now(timezone.utc)
        app_row.automation_mode = "auto" if not force_approved else "assisted"
        app_row.confirmation_reference = result.confirmation_reference
        app_row.confirmation_screenshot_path = result.screenshot_path
        app_row.error_message = None
        app_row.submission_log_json = [*(app_row.submission_log_json or []), *result.logs]
        record_audit_log(
            db,
            user_id=user.id,
            action="application_submitted",
            entity_type="application",
            entity_id=app_row.id,
            details={
                "company": app_row.company_name,
                "job_title": app_row.job_title,
                "confirmation": result.confirmation_reference,
            },
        )
    elif result.blocked_reason:
        app_row.status = ApplicationStatus.AWAITING_USER_APPROVAL.value
        app_row.error_message = result.blocked_reason
        app_row.submission_log_json = [*(app_row.submission_log_json or []), *result.logs]
    else:
        app_row.status = ApplicationStatus.SUBMISSION_FAILED.value
        app_row.error_message = result.error_message or "Submission could not be verified."
        app_row.submission_log_json = [*(app_row.submission_log_json or []), *result.logs]
        record_audit_log(
            db,
            user_id=user.id,
            action="application_submission_failed",
            entity_type="application",
            entity_id=app_row.id,
            details={"error": app_row.error_message},
        )

    db.commit()
    db.refresh(app_row)
    return app_row


def approve_and_submit_application(
    db: Session, *, user: User, application_id: str, inspect_live_page: bool = False
) -> Application:
    """Explicitly approve and attempt submission for a paused/ready application."""
    app_row = db.scalar(
        select(Application).where(Application.id == application_id, Application.user_id == user.id)
    )
    if app_row is None:
        raise LookupError("Application not found.")
    settings_row = get_or_create_automation_settings(db, user_id=user.id)
    return process_application_pipeline(
        db,
        user=user,
        app_row=app_row,
        settings_row=settings_row,
        inspect_live_page=inspect_live_page,
        force_approved=True,
    )


def update_application_status(
    db: Session,
    *,
    user: User,
    application_id: str,
    new_status: ApplicationStatus,
    confirmation_reference: str | None = None,
    notes: str | None = None,
) -> Application:
    """Allow user to update post-application tracking status (Interview/Shortlisted/Rejected/etc.)."""
    app_row = db.scalar(
        select(Application).where(Application.id == application_id, Application.user_id == user.id)
    )
    if app_row is None:
        raise LookupError("Application not found.")
    if new_status == ApplicationStatus.SUBMITTED and not (confirmation_reference or app_row.confirmation_reference):
        raise ValueError("Confirmation reference is required to manually mark an application as Submitted.")

    app_row.status = new_status.value
    if confirmation_reference:
        app_row.confirmation_reference = confirmation_reference.strip()
    if new_status == ApplicationStatus.SUBMITTED and app_row.applied_at is None:
        app_row.applied_at = datetime.now(timezone.utc)
        app_row.error_message = None
    if notes:
        app_row.submission_log_json = [*(app_row.submission_log_json or []), notes.strip()]

    record_audit_log(
        db,
        user_id=user.id,
        action="application_status_updated",
        entity_type="application",
        entity_id=app_row.id,
        details={"status": new_status.value},
    )
    db.commit()
    db.refresh(app_row)
    return app_row


def run_full_ai_workflow(
    db: Session,
    *,
    user: User,
    resume_id: str | None = None,
    inspect_live_page: bool = False,
) -> dict:
    """Execute the complete 'Start AI Job Search & Apply' workflow end-to-end."""
    search_run = execute_job_search(db, user=user, resume_id=resume_id)
    matches = run_job_matching_for_user(db, user=user, resume_id=resume_id)
    settings_row = get_or_create_automation_settings(db, user_id=user.id)

    queued_apps = list(
        db.scalars(
            select(Application).where(
                Application.user_id == user.id,
                Application.status.in_(
                    [
                        ApplicationStatus.MATCHED.value,
                        ApplicationStatus.READY_TO_APPLY.value,
                    ]
                ),
            )
        ).all()
    )

    counts = {
        "submitted": 0,
        "awaiting_approval": 0,
        "missing_information": 0,
        "failed": 0,
    }
    for app_row in queued_apps:
        updated = process_application_pipeline(
            db,
            user=user,
            app_row=app_row,
            settings_row=settings_row,
            inspect_live_page=inspect_live_page,
            force_approved=False,
        )
        if updated.status == ApplicationStatus.SUBMITTED.value:
            counts["submitted"] += 1
        elif updated.status == ApplicationStatus.AWAITING_USER_APPROVAL.value:
            counts["awaiting_approval"] += 1
        elif updated.status == ApplicationStatus.MISSING_INFORMATION.value:
            counts["missing_information"] += 1
        elif updated.status == ApplicationStatus.SUBMISSION_FAILED.value:
            counts["failed"] += 1

    search_run.total_matched = sum(1 for m in matches if m.eligibility_passed)
    search_run.total_submitted = counts["submitted"]
    db.commit()

    return {
        "search_run_id": search_run.id,
        "discovered": search_run.total_discovered,
        "duplicates_skipped": search_run.total_duplicates_skipped,
        "matched": search_run.total_matched,
        **counts,
    }
