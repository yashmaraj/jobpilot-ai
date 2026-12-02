"""Application autofill orchestration, sequential Auto Apply batch runner, and 1-button AI workflow."""

import threading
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
from app.core.database import SessionLocal
from app.core.enums import (
    ApplicationStatus,
    AutoApplyBatchStatus,
    MatchCategory,
    SUCCESSFUL_APPLIED_STATUSES,
)
from app.models.job import (
    Application,
    AutoApplyBatch,
    AutoApplyLog,
    DiscoveredJob,
    JobMatch,
)
from app.models.portal import PortalConfig
from app.models.resume import CandidateProfile, Resume
from app.models.user import AutomationSettings, User
from app.services.auth_service import record_audit_log
from app.services.duplicate_service import (
    evaluate_duplicate_against_history,
    record_activity,
    refresh_duplicate_flags_for_user,
)
from app.services.matching_service import run_job_matching_for_user
from app.services.missing_info_service import create_missing_info_requests, get_saved_answers_map
from app.services.profile_service import get_or_create_automation_settings
from app.services.search_service import execute_job_search


def _count_submitted_today(db: Session, *, user_id: str) -> int:
    start_of_day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    count = db.scalar(
        select(func.count(Application.id)).where(
            Application.user_id == user_id,
            Application.status.in_(list(SUCCESSFUL_APPLIED_STATUSES)),
            Application.applied_at >= start_of_day,
        )
    )
    return int(count or 0)


def _log_auto_apply(
    db: Session,
    *,
    user_id: str,
    action: str,
    execution_status: str,
    application_id: str | None = None,
    job_id: str | None = None,
    batch_id: str | None = None,
    error_message: str | None = None,
) -> None:
    db.add(
        AutoApplyLog(
            user_id=user_id,
            batch_id=batch_id,
            application_id=application_id,
            job_id=job_id,
            action=action,
            execution_status=execution_status,
            error_message=error_message,
        )
    )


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
    batch_id: str | None = None,
) -> Application:
    """Validate, autofill, pause on missing info/approval, or submit & verify an application."""
    if app_row.status in SUCCESSFUL_APPLIED_STATUSES:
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
        _log_auto_apply(
            db,
            user_id=user.id,
            batch_id=batch_id,
            application_id=app_row.id,
            job_id=app_row.job_id,
            action="submit_verified",
            execution_status="success",
        )
        record_activity(
            db,
            user_id=user.id,
            activity_type="application_submitted",
            description=f"Submitted application to {app_row.company_name} — {app_row.job_title} ({result.confirmation_reference}).",
        )
        refresh_duplicate_flags_for_user(db, user_id=user.id)
    elif result.blocked_reason:
        app_row.status = ApplicationStatus.AWAITING_USER_APPROVAL.value
        app_row.error_message = result.blocked_reason
        app_row.submission_log_json = [*(app_row.submission_log_json or []), *result.logs]
        _log_auto_apply(
            db,
            user_id=user.id,
            batch_id=batch_id,
            application_id=app_row.id,
            job_id=app_row.job_id,
            action="manual_action_required",
            execution_status="requires_manual_action",
            error_message=result.blocked_reason,
        )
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
        _log_auto_apply(
            db,
            user_id=user.id,
            batch_id=batch_id,
            application_id=app_row.id,
            job_id=app_row.job_id,
            action="submit_failed",
            execution_status="failed",
            error_message=app_row.error_message,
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
    if new_status in {ApplicationStatus.SUBMITTED, ApplicationStatus.APPLIED_SUCCESSFULLY} and not (
        confirmation_reference or app_row.confirmation_reference
    ):
        raise ValueError("Confirmation reference is required to manually mark an application as Applied/Submitted.")

    app_row.status = new_status.value
    if confirmation_reference:
        app_row.confirmation_reference = confirmation_reference.strip()
    if new_status in {ApplicationStatus.SUBMITTED, ApplicationStatus.APPLIED_SUCCESSFULLY} and app_row.applied_at is None:
        app_row.applied_at = datetime.now(timezone.utc)
        app_row.error_message = None
    if notes is not None:
        cleaned_note = notes.strip()
        if cleaned_note:
            app_row.notes = cleaned_note
            app_row.submission_log_json = [*(app_row.submission_log_json or []), cleaned_note]

    if new_status in {ApplicationStatus.SUBMITTED, ApplicationStatus.APPLIED_SUCCESSFULLY}:
        refresh_duplicate_flags_for_user(db, user_id=user.id)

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


def get_auto_apply_queue_summary(db: Session, *, user_id: str) -> dict:
    """Return Auto Apply queue metrics, selected jobs, latest sequential batch, and logs."""
    jobs = list(
        db.scalars(
            select(DiscoveredJob)
            .where(DiscoveredJob.user_id == user_id)
            .order_by(DiscoveredJob.source_rank.asc(), DiscoveredJob.discovered_at.desc())
        ).all()
    )
    matches = {
        m.job_id: m
        for m in db.scalars(select(JobMatch).where(JobMatch.user_id == user_id)).all()
    }
    apps = list(db.scalars(select(Application).where(Application.user_id == user_id)).all())

    already_applied = sum(
        1 for j in jobs if j.duplicate_status == "already_applied"
    )
    selected = [j for j in jobs if j.selected_for_apply and j.duplicate_status != "already_applied"]
    eligible = [
        j
        for j in jobs
        if j.is_active
        and j.duplicate_status != "already_applied"
        and (j.id not in matches or (matches[j.id].eligibility_passed and matches[j.id].match_category != MatchCategory.NOT_SUITABLE.value))
    ]
    pending_apps = sum(
        1
        for a in apps
        if a.status
        in {
            ApplicationStatus.PENDING.value,
            ApplicationStatus.MATCHED.value,
            ApplicationStatus.READY_TO_APPLY.value,
            ApplicationStatus.AWAITING_USER_APPROVAL.value,
            ApplicationStatus.MISSING_INFORMATION.value,
            ApplicationStatus.REQUIRES_MANUAL_ACTION.value,
            ApplicationStatus.IN_PROGRESS.value,
        }
    )

    latest_batch = db.scalar(
        select(AutoApplyBatch)
        .where(AutoApplyBatch.user_id == user_id)
        .order_by(AutoApplyBatch.started_at.desc())
    )
    recent_logs = list(
        db.scalars(
            select(AutoApplyLog)
            .where(AutoApplyLog.user_id == user_id)
            .order_by(AutoApplyLog.timestamp.desc())
            .limit(30)
        ).all()
    )
    return {
        "total_jobs_found": len(jobs),
        "selected_jobs": len(selected),
        "eligible_jobs": len(eligible),
        "already_applied_jobs": already_applied,
        "pending_applications": pending_apps,
        "selected_job_list": selected,
        "matches_by_job": matches,
        "latest_batch": latest_batch,
        "recent_logs": recent_logs,
    }


def _ensure_application_for_job(db: Session, *, user: User, job: DiscoveredJob) -> Application:
    """Return existing retryable/pending Application or create one without duplicating."""
    existing = db.scalar(
        select(Application).where(
            Application.user_id == user.id,
            Application.job_dedupe_hash == job.dedupe_hash,
        )
    )
    if existing is not None:
        return existing

    match = db.scalar(
        select(JobMatch).where(JobMatch.user_id == user.id, JobMatch.job_id == job.id)
    )
    primary_resume = db.scalar(
        select(Resume)
        .where(Resume.user_id == user.id)
        .order_by(Resume.is_primary.desc(), Resume.created_at.desc())
    )
    app_row = Application(
        user_id=user.id,
        job_id=job.id,
        resume_id=match.resume_id if match else (primary_resume.id if primary_resume else None),
        match_id=match.id if match else None,
        job_dedupe_hash=job.dedupe_hash,
        company_name=job.company_name,
        job_title=job.job_title,
        location=job.location,
        work_mode=job.work_mode,
        portal_key=job.portal_key,
        job_url=job.job_url,
        apply_url=job.apply_url,
        match_score=match.match_score if match else 0.0,
        vacancy_posted_at=job.posted_at,
        status=ApplicationStatus.PENDING.value,
    )
    db.add(app_row)
    db.flush()
    return app_row


def execute_sequential_batch_sync(
    db: Session,
    *,
    user_id: str,
    batch_id: str,
    inspect_live_page: bool = False,
) -> AutoApplyBatch:
    """Process selected jobs sequentially one-by-one, honoring Pause, Resume, Stop, and Duplicate Prevention."""
    user = db.scalar(select(User).where(User.id == user_id))
    batch = db.scalar(select(AutoApplyBatch).where(AutoApplyBatch.id == batch_id, AutoApplyBatch.user_id == user_id))
    if user is None or batch is None:
        raise LookupError("Auto Apply batch or user not found.")

    settings_row = get_or_create_automation_settings(db, user_id=user.id)
    job_ids = list(batch.selected_job_ids_json or [])

    for job_id in job_ids:
        db.refresh(batch)
        if batch.status in {AutoApplyBatchStatus.PAUSED.value, AutoApplyBatchStatus.STOPPED.value}:
            batch.current_job_id = None
            batch.current_job_label = None
            db.commit()
            return batch

        job = db.scalar(
            select(DiscoveredJob).where(DiscoveredJob.id == job_id, DiscoveredJob.user_id == user.id)
        )
        if job is None:
            batch.skipped_count += 1
            db.commit()
            continue

        batch.current_job_id = job.id
        batch.current_job_label = f"{job.company_name} — {job.job_title}"
        db.commit()

        # Re-check duplicate against live history before applying
        existing_apps = list(db.scalars(select(Application).where(Application.user_id == user.id)).all())
        dup = evaluate_duplicate_against_history(
            company_name=job.company_name,
            job_title=job.job_title,
            job_url=job.job_url,
            dedupe_hash=job.dedupe_hash,
            external_job_id=job.external_job_id,
            portal_key=job.portal_key,
            existing_apps=existing_apps,
        )
        if dup.duplicate_status == "already_applied" or not job.is_active:
            job.duplicate_status = "already_applied" if dup.duplicate_status == "already_applied" else job.duplicate_status
            job.selected_for_apply = False
            batch.skipped_count += 1
            _log_auto_apply(
                db,
                user_id=user.id,
                batch_id=batch.id,
                job_id=job.id,
                action="skipped_duplicate_or_inactive",
                execution_status="skipped",
                error_message=dup.reason or "Vacancy inactive or already applied.",
            )
            db.commit()
            continue

        app_row = _ensure_application_for_job(db, user=user, job=job)
        app_row.status = ApplicationStatus.IN_PROGRESS.value
        db.commit()

        updated = process_application_pipeline(
            db,
            user=user,
            app_row=app_row,
            settings_row=settings_row,
            inspect_live_page=inspect_live_page,
            force_approved=batch.authorized_by_user,
            batch_id=batch.id,
        )

        if updated.status in SUCCESSFUL_APPLIED_STATUSES:
            batch.completed_count += 1
            job.selected_for_apply = False
        elif updated.status in {
            ApplicationStatus.MISSING_INFORMATION.value,
            ApplicationStatus.AWAITING_USER_APPROVAL.value,
            ApplicationStatus.REQUIRES_MANUAL_ACTION.value,
        }:
            batch.requires_input_count += 1
        elif updated.status in {ApplicationStatus.SUBMISSION_FAILED.value, ApplicationStatus.FAILED.value}:
            batch.failed_count += 1
        else:
            batch.skipped_count += 1
        db.commit()

    db.refresh(batch)
    if batch.status == AutoApplyBatchStatus.RUNNING.value:
        batch.status = AutoApplyBatchStatus.COMPLETED.value
        batch.completed_at = datetime.now(timezone.utc)
        batch.current_job_id = None
        batch.current_job_label = None
        db.commit()
    db.refresh(batch)
    return batch


def _run_batch_in_thread(user_id: str, batch_id: str, inspect_live_page: bool) -> None:
    db = SessionLocal()
    try:
        execute_sequential_batch_sync(
            db, user_id=user_id, batch_id=batch_id, inspect_live_page=inspect_live_page
        )
    finally:
        db.close()


def start_sequential_auto_apply_batch(
    db: Session,
    *,
    user: User,
    job_ids: list[str] | None = None,
    authorized_by_user: bool = False,
    background: bool = True,
    inspect_live_page: bool = False,
) -> AutoApplyBatch:
    """Create and launch a sequential Auto Apply batch only when explicitly authorized by the user."""
    if not authorized_by_user:
        raise ValueError("Explicit user authorization is required before starting Auto Apply.")

    if job_ids:
        target_jobs = list(
            db.scalars(
                select(DiscoveredJob).where(
                    DiscoveredJob.user_id == user.id,
                    DiscoveredJob.id.in_(job_ids),
                    DiscoveredJob.duplicate_status != "already_applied",
                    DiscoveredJob.is_active.is_(True),
                )
            ).all()
        )
    else:
        target_jobs = list(
            db.scalars(
                select(DiscoveredJob).where(
                    DiscoveredJob.user_id == user.id,
                    DiscoveredJob.selected_for_apply.is_(True),
                    DiscoveredJob.duplicate_status != "already_applied",
                    DiscoveredJob.is_active.is_(True),
                )
            ).all()
        )

    if not target_jobs:
        raise ValueError("No eligible selected jobs to process (Already Applied jobs cannot be re-submitted).")

    batch = AutoApplyBatch(
        user_id=user.id,
        status=AutoApplyBatchStatus.RUNNING.value,
        authorized_by_user=True,
        selected_job_ids_json=[j.id for j in target_jobs],
        total_selected=len(target_jobs),
    )
    db.add(batch)
    record_activity(
        db,
        user_id=user.id,
        activity_type="auto_apply_started",
        description=f"Started sequential Auto Apply for {len(target_jobs)} selected job(s).",
    )
    db.commit()
    db.refresh(batch)

    if background:
        t = threading.Thread(
            target=_run_batch_in_thread,
            args=(user.id, batch.id, inspect_live_page),
            daemon=True,
        )
        t.start()
        return batch
    return execute_sequential_batch_sync(
        db, user_id=user.id, batch_id=batch.id, inspect_live_page=inspect_live_page
    )


def control_auto_apply_batch(
    db: Session, *, user: User, batch_id: str, action: str, background: bool = True
) -> AutoApplyBatch:
    """Pause, resume, or stop a sequential Auto Apply batch."""
    batch = db.scalar(
        select(AutoApplyBatch).where(AutoApplyBatch.id == batch_id, AutoApplyBatch.user_id == user.id)
    )
    if batch is None:
        raise LookupError("Auto Apply batch not found.")

    if action == "pause":
        batch.status = AutoApplyBatchStatus.PAUSED.value
        db.commit()
    elif action == "stop":
        batch.status = AutoApplyBatchStatus.STOPPED.value
        batch.completed_at = datetime.now(timezone.utc)
        batch.current_job_id = None
        batch.current_job_label = None
        db.commit()
    elif action == "resume":
        batch.status = AutoApplyBatchStatus.RUNNING.value
        db.commit()
        processed = (
            batch.completed_count
            + batch.failed_count
            + batch.requires_input_count
            + batch.skipped_count
        )
        remaining = list(batch.selected_job_ids_json or [])[processed:]
        if remaining:
            batch.selected_job_ids_json = remaining
            db.commit()
            if background:
                t = threading.Thread(
                    target=_run_batch_in_thread,
                    args=(user.id, batch.id, False),
                    daemon=True,
                )
                t.start()
            else:
                return execute_sequential_batch_sync(db, user_id=user.id, batch_id=batch.id)
        else:
            batch.status = AutoApplyBatchStatus.COMPLETED.value
            batch.completed_at = datetime.now(timezone.utc)
            db.commit()
    else:
        raise ValueError(f"Unsupported control action: {action}")

    db.refresh(batch)
    return batch


def retry_failed_applications(
    db: Session, *, user: User, background: bool = False
) -> AutoApplyBatch:
    """Retry failed applications by re-queuing their DiscoveredJob IDs without creating duplicates."""
    failed_apps = list(
        db.scalars(
            select(Application).where(
                Application.user_id == user.id,
                Application.status.in_(
                    [ApplicationStatus.FAILED.value, ApplicationStatus.SUBMISSION_FAILED.value]
                ),
            )
        ).all()
    )
    if not failed_apps:
        raise ValueError("No failed applications found to retry.")
    job_ids = [a.job_id for a in failed_apps]
    return start_sequential_auto_apply_batch(
        db,
        user=user,
        job_ids=job_ids,
        authorized_by_user=True,
        background=background,
    )
