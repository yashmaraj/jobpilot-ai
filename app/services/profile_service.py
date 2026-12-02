"""Candidate profile creation, editing, and AI provider settings service."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm_client import resolve_llm_config
from app.ai.resume_parser import parse_resume_with_ai, suggest_roles_from_skills
from app.core.config import get_settings
from app.core.security import encrypt_sensitive_value
from app.models.resume import CandidateProfile, Resume
from app.models.user import AutomationSettings, User
from app.services.auth_service import record_audit_log
from app.services.resume_service import get_user_resume_or_raise


def get_or_create_automation_settings(db: Session, *, user_id: str) -> AutomationSettings:
    """Return user's AutomationSettings, creating defaults if missing."""
    settings_row = db.scalar(
        select(AutomationSettings).where(AutomationSettings.user_id == user_id)
    )
    if settings_row is None:
        app_settings = get_settings()
        settings_row = AutomationSettings(
            user_id=user_id,
            auto_submit_enabled=app_settings.default_auto_submit,
            require_approval_before_submit=True,
            min_match_score_to_apply=app_settings.default_min_match_score,
            max_applications_per_day=app_settings.default_max_applications_per_day,
            llm_provider=app_settings.llm_provider,
            ollama_base_url=app_settings.ollama_base_url,
            ollama_model=app_settings.ollama_model,
            gemini_model=app_settings.gemini_model,
        )
        db.add(settings_row)
        db.commit()
        db.refresh(settings_row)
    return settings_row


def update_automation_settings(
    db: Session,
    *,
    user: User,
    auto_submit_enabled: bool | None = None,
    require_approval_before_submit: bool | None = None,
    min_match_score_to_apply: int | None = None,
    max_applications_per_day: int | None = None,
    llm_provider: str | None = None,
    ollama_base_url: str | None = None,
    ollama_model: str | None = None,
    gemini_model: str | None = None,
    gemini_api_key: str | None = None,
) -> AutomationSettings:
    """Update user's AI provider (Ollama/Gemini/rule_only) and safety settings."""
    row = get_or_create_automation_settings(db, user_id=user.id)
    if auto_submit_enabled is not None:
        row.auto_submit_enabled = auto_submit_enabled
    if require_approval_before_submit is not None:
        row.require_approval_before_submit = require_approval_before_submit
    if min_match_score_to_apply is not None:
        row.min_match_score_to_apply = min_match_score_to_apply
    if max_applications_per_day is not None:
        row.max_applications_per_day = max_applications_per_day
    if llm_provider is not None:
        row.llm_provider = llm_provider
    if ollama_base_url is not None and ollama_base_url.strip():
        row.ollama_base_url = ollama_base_url.strip()
    if ollama_model is not None and ollama_model.strip():
        row.ollama_model = ollama_model.strip()
    if gemini_model is not None and gemini_model.strip():
        row.gemini_model = gemini_model.strip()
    if gemini_api_key is not None:
        cleaned = gemini_api_key.strip()
        row.gemini_api_key_encrypted = encrypt_sensitive_value(cleaned) if cleaned else None

    record_audit_log(
        db,
        user_id=user.id,
        action="automation_settings_updated",
        entity_type="automation_settings",
        entity_id=row.id,
        details={"llm_provider": row.llm_provider},
    )
    db.commit()
    db.refresh(row)
    return row


def parse_resume_to_profile(
    db: Session,
    *,
    user: User,
    resume_id: str,
) -> tuple[CandidateProfile, str]:
    """Parse an uploaded resume and upsert its structured CandidateProfile."""
    resume: Resume = get_user_resume_or_raise(db, user_id=user.id, resume_id=resume_id)
    raw_text = resume.raw_text or ""
    if not raw_text.strip():
        raise ValueError("Resume has no extractable text to parse.")

    user_settings = get_or_create_automation_settings(db, user_id=user.id)
    llm_config = resolve_llm_config(user_settings)
    parsed, parser_mode = parse_resume_with_ai(raw_text, llm_config)

    profile = db.scalar(
        select(CandidateProfile).where(
            CandidateProfile.resume_id == resume.id,
            CandidateProfile.user_id == user.id,
        )
    )
    if profile is None:
        profile = CandidateProfile(user_id=user.id, resume_id=resume.id)
        db.add(profile)

    profile.full_name = parsed.get("full_name") or user.full_name
    profile.email = parsed.get("email") or user.email
    profile.phone = parsed.get("phone")
    profile.location = parsed.get("location")
    profile.headline = parsed.get("headline")
    profile.current_job_title = parsed.get("current_job_title")
    profile.summary = parsed.get("summary")
    profile.total_experience_years = float(parsed.get("total_experience_years") or 0.0)
    profile.college = parsed.get("college")
    profile.graduation_year = parsed.get("graduation_year")
    profile.education_json = parsed.get("education") or []
    profile.experience_json = parsed.get("experience") or []
    profile.projects_json = parsed.get("projects") or []
    profile.skills_json = parsed.get("skills") or []
    profile.programming_languages_json = parsed.get("programming_languages") or []
    profile.frameworks_json = parsed.get("frameworks") or []
    profile.tools_json = parsed.get("tools") or []
    profile.spoken_languages_json = parsed.get("spoken_languages") or []
    profile.certifications_json = parsed.get("certifications") or []
    profile.links_json = parsed.get("links") or {}
    profile.suggested_roles_json = parsed.get("suggested_roles") or []

    record_audit_log(
        db,
        user_id=user.id,
        action="resume_parsed",
        entity_type="candidate_profile",
        entity_id=resume.id,
        details={"parser_mode": parser_mode, "skills_count": len(profile.skills_json)},
    )
    db.commit()
    db.refresh(profile)
    return profile, parser_mode


def list_user_profiles(db: Session, *, user_id: str) -> list[CandidateProfile]:
    """List all structured candidate profiles belonging to the user."""
    return list(
        db.scalars(
            select(CandidateProfile)
            .where(CandidateProfile.user_id == user_id)
            .order_by(CandidateProfile.updated_at.desc())
        ).all()
    )


def get_user_profile_or_raise(db: Session, *, user_id: str, profile_id: str) -> CandidateProfile:
    """Fetch a candidate profile strictly scoped to the user."""
    profile = db.scalar(
        select(CandidateProfile).where(
            CandidateProfile.id == profile_id,
            CandidateProfile.user_id == user_id,
        )
    )
    if profile is None:
        raise LookupError("Candidate profile not found.")
    return profile


def update_user_profile(
    db: Session,
    *,
    user_id: str,
    profile_id: str,
    updates: dict,
) -> CandidateProfile:
    """Allow the user to edit/verify their parsed CandidateProfile fields."""
    profile = get_user_profile_or_raise(db, user_id=user_id, profile_id=profile_id)
    field_map = {
        "full_name": "full_name",
        "email": "email",
        "phone": "phone",
        "location": "location",
        "headline": "headline",
        "current_job_title": "current_job_title",
        "summary": "summary",
        "total_experience_years": "total_experience_years",
        "college": "college",
        "graduation_year": "graduation_year",
        "skills": "skills_json",
        "programming_languages": "programming_languages_json",
        "frameworks": "frameworks_json",
        "tools": "tools_json",
        "spoken_languages": "spoken_languages_json",
        "certifications": "certifications_json",
        "links": "links_json",
    }
    for req_key, model_attr in field_map.items():
        if req_key in updates and updates[req_key] is not None:
            setattr(profile, model_attr, updates[req_key])

    if "skills" in updates and updates["skills"] is not None:
        profile.suggested_roles_json = suggest_roles_from_skills(profile.skills_json)

    db.commit()
    db.refresh(profile)
    return profile
