"""AI Job Matching and Eligibility Ranking REST endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.enums import MatchCategory
from app.models.job import DiscoveredJob, JobMatch
from app.models.user import User
from app.schemas.match import JobMatchResponse, MatchingSummaryResponse, RunMatchingRequest
from app.services.matching_service import list_user_matches, run_job_matching_for_user

router = APIRouter(prefix="/matches", tags=["AI Job Matching"])


def _to_match_resp(m: JobMatch, j: DiscoveredJob) -> JobMatchResponse:
    return JobMatchResponse(
        id=m.id,
        job_id=m.job_id,
        resume_id=m.resume_id,
        company_name=j.company_name,
        job_title=j.job_title,
        location=j.location,
        work_mode=j.work_mode,
        portal_key=j.portal_key,
        job_url=j.job_url,
        apply_url=j.apply_url,
        match_score=m.match_score,
        match_category=m.match_category,
        eligibility_passed=m.eligibility_passed,
        eligibility_notes=m.eligibility_notes,
        score_breakdown=m.score_breakdown_json or {},
        match_reasons=m.match_reasons_json or [],
        missing_skills=m.missing_skills_json or [],
        created_at=m.created_at,
    )


def _build_summary(rows: list[tuple[JobMatch, DiscoveredJob]]) -> MatchingSummaryResponse:
    items = [_to_match_resp(m, j) for m, j in rows]
    return MatchingSummaryResponse(
        total_evaluated=len(items),
        excellent_count=sum(1 for i in items if i.match_category == MatchCategory.EXCELLENT.value),
        good_count=sum(1 for i in items if i.match_category == MatchCategory.GOOD.value),
        partial_count=sum(1 for i in items if i.match_category == MatchCategory.PARTIAL.value),
        not_suitable_count=sum(1 for i in items if i.match_category == MatchCategory.NOT_SUITABLE.value),
        matches=items,
    )


@router.post("/run", response_model=MatchingSummaryResponse)
def run_matching(
    payload: RunMatchingRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MatchingSummaryResponse:
    req = payload or RunMatchingRequest()
    try:
        run_job_matching_for_user(db, user=current_user, resume_id=req.resume_id)
    except (ValueError, LookupError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _build_summary(list_user_matches(db, user_id=current_user.id))


@router.get("", response_model=MatchingSummaryResponse)
def get_matches(
    category: str | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MatchingSummaryResponse:
    return _build_summary(list_user_matches(db, user_id=current_user.id, category=category))
