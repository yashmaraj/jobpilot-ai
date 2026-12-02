"""Candidate profile parsing, retrieval, editing, and AI settings REST endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.models.resume import CandidateProfile
from app.models.user import AutomationSettings, User
from app.schemas.profile import (
    AutomationSettingsResponse,
    AutomationSettingsUpdateRequest,
    CandidateProfileResponse,
    CandidateProfileUpdateRequest,
)
from app.services.profile_service import (
    get_or_create_automation_settings,
    get_user_profile_or_raise,
    list_user_profiles,
    parse_resume_to_profile,
    update_automation_settings,
    update_user_profile,
)

router = APIRouter(tags=["Candidate Profiles & AI Settings"])


def _to_profile_response(p: CandidateProfile, parser_mode: str = "saved") -> CandidateProfileResponse:
    return CandidateProfileResponse(
        id=p.id,
        user_id=p.user_id,
        resume_id=p.resume_id,
        full_name=p.full_name,
        email=p.email,
        phone=p.phone,
        location=p.location,
        headline=p.headline,
        current_job_title=p.current_job_title,
        summary=p.summary,
        total_experience_years=p.total_experience_years,
        college=p.college,
        graduation_year=p.graduation_year,
        education=p.education_json or [],
        experience=p.experience_json or [],
        projects=p.projects_json or [],
        skills=p.skills_json or [],
        programming_languages=p.programming_languages_json or [],
        frameworks=p.frameworks_json or [],
        tools=p.tools_json or [],
        spoken_languages=p.spoken_languages_json or [],
        certifications=p.certifications_json or [],
        links=p.links_json or {},
        suggested_roles=p.suggested_roles_json or [],
        parser_mode=parser_mode,
        parsed_at=p.parsed_at,
        updated_at=p.updated_at,
    )


def _to_settings_response(s: AutomationSettings) -> AutomationSettingsResponse:
    app_settings = get_settings()
    return AutomationSettingsResponse(
        auto_submit_enabled=s.auto_submit_enabled,
        require_approval_before_submit=s.require_approval_before_submit,
        min_match_score_to_apply=s.min_match_score_to_apply,
        max_applications_per_day=s.max_applications_per_day,
        llm_provider=s.llm_provider,
        ollama_base_url=s.ollama_base_url,
        ollama_model=s.ollama_model,
        gemini_model=s.gemini_model,
        has_gemini_api_key=bool(s.gemini_api_key_encrypted or app_settings.gemini_api_key),
    )


@router.post("/profiles/parse/{resume_id}", response_model=CandidateProfileResponse)
def parse_resume(
    resume_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CandidateProfileResponse:
    """Parse (or re-parse) a resume into a structured CandidateProfile."""
    try:
        profile, mode = parse_resume_to_profile(db, user=current_user, resume_id=resume_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_profile_response(profile, parser_mode=mode)


@router.get("/profiles", response_model=list[CandidateProfileResponse])
def list_profiles(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CandidateProfileResponse]:
    """List all structured candidate profiles owned by the authenticated user."""
    return [_to_profile_response(p) for p in list_user_profiles(db, user_id=current_user.id)]


@router.get("/profiles/{profile_id}", response_model=CandidateProfileResponse)
def get_profile(
    profile_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CandidateProfileResponse:
    """Get a single structured candidate profile owned by the user."""
    try:
        profile = get_user_profile_or_raise(db, user_id=current_user.id, profile_id=profile_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_profile_response(profile)


@router.put("/profiles/{profile_id}", response_model=CandidateProfileResponse)
def edit_profile(
    profile_id: str,
    payload: CandidateProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CandidateProfileResponse:
    """Edit/verify parsed candidate profile fields."""
    try:
        profile = update_user_profile(
            db,
            user_id=current_user.id,
            profile_id=profile_id,
            updates=payload.model_dump(exclude_unset=True),
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_profile_response(profile)


@router.get("/settings/automation", response_model=AutomationSettingsResponse)
def get_automation_settings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationSettingsResponse:
    """Get the user's AI provider (Ollama / Gemini / rule_only) and safety settings."""
    row = get_or_create_automation_settings(db, user_id=current_user.id)
    return _to_settings_response(row)


@router.put("/settings/automation", response_model=AutomationSettingsResponse)
def put_automation_settings(
    payload: AutomationSettingsUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AutomationSettingsResponse:
    """Update AI provider, encrypted Gemini API key, Ollama endpoint, or automation limits."""
    row = update_automation_settings(
        db,
        user=current_user,
        **payload.model_dump(exclude_unset=True),
    )
    return _to_settings_response(row)
