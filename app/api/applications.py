"""Applications, Missing Info Assistant, 1-Button Workflow, and Dashboard REST endpoints."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.job import Application
from app.models.user import User
from app.schemas.application import (
    ApplicationResponse,
    ApplicationStatusUpdateRequest,
    DashboardOverviewResponse,
    MissingInfoAnswerRequest,
    MissingInfoRequestResponse,
    SavedCandidateAnswerResponse,
    WorkflowStartRequest,
    WorkflowStartResponse,
)
from app.services.application_service import (
    approve_and_submit_application,
    run_full_ai_workflow,
    update_application_status,
)
from app.services.dashboard_service import get_dashboard_overview, list_application_history
from app.services.missing_info_service import (
    answer_missing_info_request,
    delete_saved_answer,
    list_missing_info_requests,
    list_saved_answers,
)

router = APIRouter(tags=["Applications, Assistant & Dashboard"])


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
        automation_mode=a.automation_mode,
        job_url=a.job_url,
        apply_url=a.apply_url,
        confirmation_reference=a.confirmation_reference,
        error_message=a.error_message,
        submission_log=a.submission_log_json or [],
        updated_at=a.updated_at,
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
    return DashboardOverviewResponse(**get_dashboard_overview(db, user_id=current_user.id))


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
