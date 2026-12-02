"""Applications, sequential Auto Apply, Missing Info, Tracker, Dashboard, and Backup REST endpoints."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.enums import to_tracker_status
from app.models.job import Application, AutoApplyBatch
from app.models.user import User
from app.schemas.application import (
    ApplicationResponse,
    ApplicationStatusUpdateRequest,
    AutoApplyBatchResponse,
    AutoApplyControlRequest,
    AutoApplyStartRequest,
    DashboardOverviewResponse,
    MissingInfoAnswerRequest,
    MissingInfoRequestResponse,
    SavedCandidateAnswerResponse,
    UserSettingsUpdateRequest,
    WorkflowStartRequest,
    WorkflowStartResponse,
)
from app.services.application_service import (
    approve_and_submit_application,
    control_auto_apply_batch,
    get_auto_apply_queue_summary,
    retry_failed_applications,
    run_full_ai_workflow,
    start_sequential_auto_apply_batch,
    update_application_status,
)
from app.services.backup_service import (
    export_user_backup_bundle,
    get_or_create_user_settings,
    restore_user_backup_bundle,
    update_user_settings,
)
from app.services.dashboard_service import get_dashboard_overview, list_application_history
from app.services.missing_info_service import (
    answer_missing_info_request,
    delete_saved_answer,
    list_missing_info_requests,
    list_saved_answers,
)

router = APIRouter(tags=["Applications, Auto Apply & Tracker"])


def _to_app_resp(a: Application, resume_title: str | None = None) -> ApplicationResponse:
    return ApplicationResponse(
        id=a.id,
        job_id=a.job_id,
        resume_id=a.resume_id,
        resume_title=resume_title,
        company_name=a.company_name,
        job_title=a.job_title,
        location=a.location,
        work_mode=a.work_mode,
        portal_key=a.portal_key,
        match_score=a.match_score,
        vacancy_posted_at=a.vacancy_posted_at,
        applied_at=a.applied_at,
        status=a.status,
        tracker_status=to_tracker_status(a.status),
        automation_mode=a.automation_mode,
        job_url=a.job_url,
        apply_url=a.apply_url,
        confirmation_reference=a.confirmation_reference,
        error_message=a.error_message,
        notes=a.notes,
        submission_log=a.submission_log_json or [],
        updated_at=a.updated_at,
    )


def _to_batch_resp(b: AutoApplyBatch) -> AutoApplyBatchResponse:
    return AutoApplyBatchResponse(
        id=b.id,
        status=b.status,
        total_selected=b.total_selected,
        completed_count=b.completed_count,
        failed_count=b.failed_count,
        requires_input_count=b.requires_input_count,
        skipped_count=b.skipped_count,
        current_job_id=b.current_job_id,
        current_job_label=b.current_job_label,
        started_at=b.started_at,
        updated_at=b.updated_at,
        completed_at=b.completed_at,
    )


@router.post("/workflow/start", response_model=WorkflowStartResponse)
def start_ai_workflow(
    payload: WorkflowStartRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkflowStartResponse:
    """One-button 'Start AI Job Search & Apply' orchestrator."""
    req = payload or WorkflowStartRequest()
    try:
        summary = run_full_ai_workflow(db, user=current_user, resume_id=req.resume_id)
    except (ValueError, LookupError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return WorkflowStartResponse(**summary)


@router.get("/dashboard/overview", response_model=DashboardOverviewResponse)
def dashboard_overview(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DashboardOverviewResponse:
    data = get_dashboard_overview(db, user_id=current_user.id)
    data.pop("latest_batch", None)
    data.pop("recent_activities", None)
    return DashboardOverviewResponse(**data)


@router.get("/auto-apply/queue")
def get_auto_apply_queue(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    q = get_auto_apply_queue_summary(db, user_id=current_user.id)
    batch = q["latest_batch"]
    return {
        "total_jobs_found": q["total_jobs_found"],
        "selected_jobs": q["selected_jobs"],
        "eligible_jobs": q["eligible_jobs"],
        "already_applied_jobs": q["already_applied_jobs"],
        "pending_applications": q["pending_applications"],
        "latest_batch": _to_batch_resp(batch).model_dump() if batch else None,
        "selected_job_ids": [j.id for j in q["selected_job_list"]],
    }


@router.post("/auto-apply/start", response_model=AutoApplyBatchResponse)
def start_auto_apply(
    payload: AutoApplyStartRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutoApplyBatchResponse:
    try:
        batch = start_sequential_auto_apply_batch(
            db,
            user=current_user,
            job_ids=payload.job_ids,
            authorized_by_user=payload.authorized_by_user,
            background=payload.background,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_batch_resp(batch)


@router.post("/auto-apply/batches/{batch_id}/control", response_model=AutoApplyBatchResponse)
def control_auto_apply(
    batch_id: str,
    payload: AutoApplyControlRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutoApplyBatchResponse:
    try:
        batch = control_auto_apply_batch(
            db, user=current_user, batch_id=batch_id, action=payload.action
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_batch_resp(batch)


@router.post("/auto-apply/retry-failed", response_model=AutoApplyBatchResponse)
def retry_failed_apps(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutoApplyBatchResponse:
    try:
        batch = retry_failed_applications(db, user=current_user, background=False)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_batch_resp(batch)


@router.get("/applications", response_model=list[ApplicationResponse])
def get_applications(
    company: str | None = None,
    role: str | None = None,
    location: str | None = None,
    portal: str | None = None,
    app_status: str | None = Query(default=None, alias="status"),
    min_score: float | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    only_already_applied: bool = False,
    sort_dir: str = "desc",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ApplicationResponse]:
    rows = list_application_history(
        db,
        user_id=current_user.id,
        company=company,
        role=role,
        location=location,
        portal=portal,
        status=app_status,
        min_score=min_score,
        date_from=date_from,
        date_to=date_to,
        only_already_applied=only_already_applied,
        sort_dir=sort_dir,
    )
    return [_to_app_resp(a, r_title) for a, r_title in rows]


@router.post("/applications/{application_id}/approve", response_model=ApplicationResponse)
def approve_application(
    application_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApplicationResponse:
    try:
        app_row = approve_and_submit_application(
            db, user=current_user, application_id=application_id
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_app_resp(app_row)


@router.put("/applications/{application_id}/status", response_model=ApplicationResponse)
def patch_application_status(
    application_id: str,
    payload: ApplicationStatusUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApplicationResponse:
    try:
        app_row = update_application_status(
            db,
            user=current_user,
            application_id=application_id,
            new_status=payload.status,
            confirmation_reference=payload.confirmation_reference,
            notes=payload.notes,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_app_resp(app_row)


@router.get("/missing-info", response_model=list[MissingInfoRequestResponse])
def get_missing_info(
    req_status: str | None = Query(default="pending", alias="status"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[MissingInfoRequestResponse]:
    rows = list_missing_info_requests(db, user_id=current_user.id, status=req_status)
    return [
        MissingInfoRequestResponse(
            id=req.id,
            application_id=req.application_id,
            company_name=app.company_name,
            job_title=app.job_title,
            field_key=req.field_key,
            question_text=req.question_text,
            field_type=req.field_type,
            options=req.options_json or [],
            reason_needed=req.reason_needed,
            is_sensitive=req.is_sensitive,
            status=req.status,
            created_at=req.created_at,
        )
        for req, app in rows
    ]


@router.post("/missing-info/{request_id}/answer")
def submit_missing_info_answer(
    request_id: str,
    payload: MissingInfoAnswerRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        req, app_row = answer_missing_info_request(
            db,
            user=current_user,
            request_id=request_id,
            answer_text=payload.answer,
            save_to_profile=payload.save_to_profile,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "request_id": req.id,
        "status": req.status,
        "application_id": app_row.id,
        "application_status": app_row.status,
    }


@router.get("/profile/answers", response_model=list[SavedCandidateAnswerResponse])
def get_saved_profile_answers(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SavedCandidateAnswerResponse]:
    return [
        SavedCandidateAnswerResponse(**item)
        for item in list_saved_answers(db, user_id=current_user.id)
    ]


@router.delete("/profile/answers/{answer_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_saved_profile_answer(
    answer_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    try:
        delete_saved_answer(db, user_id=current_user.id, answer_id=answer_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/settings/user")
def get_user_settings_api(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    row = get_or_create_user_settings(db, user_id=current_user.id)
    return {
        "notification_preferences": row.notification_preferences_json,
        "auto_apply_preferences": row.auto_apply_preferences_json,
        "other_settings": row.other_settings_json,
    }


@router.put("/settings/user")
def put_user_settings_api(
    payload: UserSettingsUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    row = update_user_settings(
        db,
        user=current_user,
        notification_preferences=payload.notification_preferences,
        auto_apply_preferences=payload.auto_apply_preferences,
        other_settings=payload.other_settings,
    )
    return {
        "notification_preferences": row.notification_preferences_json,
        "auto_apply_preferences": row.auto_apply_preferences_json,
        "other_settings": row.other_settings_json,
    }


@router.get("/settings/backup")
def export_backup_api(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return export_user_backup_bundle(db, user=current_user)


@router.post("/settings/restore")
def restore_backup_api(
    bundle: dict,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        restored = restore_user_backup_bundle(db, user=current_user, bundle=bundle)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"status": "restored", "counts": restored}
