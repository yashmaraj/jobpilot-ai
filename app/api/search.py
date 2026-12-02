"""Job search orchestration, primary/secondary connectors, saved jobs, selection, and URL import."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.job import DiscoveredJob, SearchRun
from app.models.portal import CompanyCareerSource
from app.models.user import User
from app.schemas.search import (
    CompanySourceCreate,
    CompanySourceResponse,
    DirectJobImportRequest,
    DiscoveredJobResponse,
    JobSelectionRequest,
    SearchRunRequest,
    SearchRunResponse,
)
from app.services.matching_service import run_job_matching_for_user
from app.services.search_service import (
    add_company_career_source,
    delete_company_career_source,
    execute_job_search,
    import_direct_job_url,
    list_company_sources_for_user,
    list_unified_jobs_for_user,
    list_user_search_runs,
    set_jobs_selection,
    toggle_saved_job,
)

router = APIRouter(tags=["Job Search & Connectors"])


def _to_company_resp(s: CompanyCareerSource) -> CompanySourceResponse:
    return CompanySourceResponse(
        id=s.id,
        company_name=s.company_name,
        company_sector=s.company_sector,
        career_url=s.career_url,
        ats_type=s.ats_type,
        board_token=s.board_token,
        is_active=s.is_active,
        is_global=s.user_id is None,
    )


def _to_run_resp(r: SearchRun) -> SearchRunResponse:
    return SearchRunResponse(
        id=r.id,
        status=r.status,
        duration_days=r.duration_days,
        total_discovered=r.total_discovered,
        total_duplicates_skipped=r.total_duplicates_skipped,
        sources_summary=r.sources_summary_json or {},
        started_at=r.started_at,
        completed_at=r.completed_at,
    )


def _to_job_resp(row: dict) -> DiscoveredJobResponse:
    j: DiscoveredJob = row["job"]
    return DiscoveredJobResponse(
        id=j.id,
        portal_key=j.portal_key,
        source_tier=j.source_tier,
        source_rank=j.source_rank,
        company_name=j.company_name,
        job_title=j.job_title,
        location=j.location,
        work_mode=j.work_mode,
        employment_type=j.employment_type,
        salary_text=j.salary_text,
        experience_required=j.experience_required,
        apply_type=j.apply_type,
        job_url=j.job_url,
        apply_url=j.apply_url,
        posted_at=j.posted_at,
        is_active=j.is_active,
        verification_status=j.verification_status,
        selected_for_apply=j.selected_for_apply,
        duplicate_status=j.duplicate_status,
        duplicate_review_required=j.duplicate_review_required,
        match_score=row.get("match_score"),
        match_category=row.get("match_category"),
        application_status=row.get("application_status"),
        is_saved=bool(row.get("is_saved")),
        discovered_at=j.discovered_at,
    )


@router.get("/sources/companies", response_model=list[CompanySourceResponse])
def list_company_sources(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CompanySourceResponse]:
    return [_to_company_resp(s) for s in list_company_sources_for_user(db, user_id=current_user.id)]


@router.post("/sources/companies", response_model=CompanySourceResponse, status_code=status.HTTP_201_CREATED)
def create_company_source(
    payload: CompanySourceCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CompanySourceResponse:
    try:
        row = add_company_career_source(
            db,
            user_id=current_user.id,
            company_name=payload.company_name,
            company_sector=payload.company_sector,
            career_url=payload.career_url,
            ats_type=payload.ats_type,
            board_token=payload.board_token,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_company_resp(row)


@router.delete("/sources/companies/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_company_source(
    source_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    try:
        delete_company_career_source(db, user_id=current_user.id, source_id=source_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/search/run", response_model=SearchRunResponse)
def trigger_job_search(
    payload: SearchRunRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SearchRunResponse:
    req = payload or SearchRunRequest()
    try:
        run = execute_job_search(
            db,
            user=current_user,
            resume_id=req.resume_id,
            portal_keys=req.portal_keys,
        )
        # Immediately compute AI Match Scores when a resume exists
        try:
            run_job_matching_for_user(db, user=current_user, resume_id=req.resume_id)
        except ValueError:
            pass
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_run_resp(run)


@router.post("/search/import-url", response_model=DiscoveredJobResponse, status_code=status.HTTP_201_CREATED)
def import_job_by_url(
    payload: DirectJobImportRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DiscoveredJobResponse:
    try:
        job = import_direct_job_url(db, user=current_user, **payload.model_dump())
        try:
            run_job_matching_for_user(db, user=current_user)
        except ValueError:
            pass
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    rows = [r for r in list_unified_jobs_for_user(db, user_id=current_user.id) if r["job"].id == job.id]
    return _to_job_resp(rows[0])


@router.get("/search/runs", response_model=list[SearchRunResponse])
def get_search_runs(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SearchRunResponse]:
    return [_to_run_resp(r) for r in list_user_search_runs(db, user_id=current_user.id)]


@router.get("/jobs", response_model=list[DiscoveredJobResponse])
def get_discovered_jobs(
    q: str | None = None,
    source_tier: str | None = None,
    portal: str | None = None,
    work_mode: str | None = None,
    employment_type: str | None = None,
    only_saved: bool = False,
    hide_already_applied: bool = False,
    sort_by: str = "priority",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DiscoveredJobResponse]:
    rows = list_unified_jobs_for_user(
        db,
        user_id=current_user.id,
        q=q,
        source_tier=source_tier,
        portal=portal,
        work_mode=work_mode,
        employment_type=employment_type,
        only_saved=only_saved,
        hide_already_applied=hide_already_applied,
        sort_by=sort_by,
    )
    return [_to_job_resp(r) for r in rows]


@router.post("/jobs/select")
def select_jobs_for_apply(
    payload: JobSelectionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    updated = set_jobs_selection(
        db, user_id=current_user.id, job_ids=payload.job_ids, selected=payload.selected
    )
    return {"updated": updated}


@router.post("/jobs/{job_id}/save")
def save_job(
    job_id: str,
    save: bool = True,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        is_saved = toggle_saved_job(db, user_id=current_user.id, job_id=job_id, save=save)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {"job_id": job_id, "is_saved": is_saved}
