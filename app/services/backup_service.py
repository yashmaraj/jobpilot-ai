"""User settings CRUD and centralized database backup / restore service."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import encrypt_sensitive_value
from app.models.job import Application, DiscoveredJob, SavedJob
from app.models.portal import CompanyCareerSource
from app.models.preference import JobPreference, PreferredLocation, PreferredRole
from app.models.resume import CandidateAnswer, CandidateProfile, Resume
from app.models.user import AutomationSettings, User, UserSettings
from app.services.auth_service import record_audit_log
from app.services.duplicate_service import record_activity


def get_or_create_user_settings(db: Session, *, user_id: str) -> UserSettings:
    row = db.scalar(select(UserSettings).where(UserSettings.user_id == user_id))
    if row is None:
        row = UserSettings(user_id=user_id)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def update_user_settings(
    db: Session,
    *,
    user: User,
    notification_preferences: dict[str, Any] | None = None,
    auto_apply_preferences: dict[str, Any] | None = None,
    other_settings: dict[str, Any] | None = None,
) -> UserSettings:
    row = get_or_create_user_settings(db, user_id=user.id)
    if notification_preferences is not None:
        row.notification_preferences_json = {**(row.notification_preferences_json or {}), **notification_preferences}
    if auto_apply_preferences is not None:
        row.auto_apply_preferences_json = {**(row.auto_apply_preferences_json or {}), **auto_apply_preferences}
    if other_settings is not None:
        row.other_settings_json = {**(row.other_settings_json or {}), **other_settings}
    record_activity(
        db,
        user_id=user.id,
        activity_type="settings_updated",
        description="Updated notification and auto-apply settings.",
    )
    db.commit()
    db.refresh(row)
    return row


def export_user_backup_bundle(db: Session, *, user: User) -> dict[str, Any]:
    """Export all user-isolated records from the centralized database as a portable JSON backup."""
    profiles = list(db.scalars(select(CandidateProfile).where(CandidateProfile.user_id == user.id)).all())
    resumes = list(db.scalars(select(Resume).where(Resume.user_id == user.id)).all())
    pref = db.scalar(select(JobPreference).where(JobPreference.user_id == user.id))
    locs = list(db.scalars(select(PreferredLocation).where(PreferredLocation.user_id == user.id)).all())
    roles = list(db.scalars(select(PreferredRole).where(PreferredRole.user_id == user.id)).all())
    apps = list(db.scalars(select(Application).where(Application.user_id == user.id)).all())
    answers = list(db.scalars(select(CandidateAnswer).where(CandidateAnswer.user_id == user.id)).all())
    company_sources = list(
        db.scalars(select(CompanyCareerSource).where(CompanyCareerSource.user_id == user.id)).all()
    )
    auto_settings = db.scalar(select(AutomationSettings).where(AutomationSettings.user_id == user.id))
    user_settings = get_or_create_user_settings(db, user_id=user.id)

    return {
        "schema_version": "2.0",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "user": {"id": user.id, "email": user.email, "full_name": user.full_name},
        "resumes_metadata": [
            {
                "id": r.id,
                "title": r.title,
                "original_filename": r.original_filename,
                "file_type": r.file_type,
                "is_primary": r.is_primary,
                "is_active": r.is_active,
            }
            for r in resumes
        ],
        "candidate_profiles": [
            {
                "id": p.id,
                "resume_id": p.resume_id,
                "full_name": p.full_name,
                "email": p.email,
                "phone": p.phone,
                "location": p.location,
                "current_job_title": p.current_job_title,
                "college": p.college,
                "graduation_year": p.graduation_year,
                "total_experience_years": p.total_experience_years,
                "skills": p.skills_json,
                "programming_languages": p.programming_languages_json,
                "frameworks": p.frameworks_json,
                "tools": p.tools_json,
                "spoken_languages": p.spoken_languages_json,
                "education": p.education_json,
                "experience": p.experience_json,
                "projects": p.projects_json,
                "certifications": p.certifications_json,
                "links": p.links_json,
            }
            for p in profiles
        ],
        "job_preferences": {
            "search_duration_days": pref.search_duration_days if pref else 7,
            "experience_level": pref.experience_level if pref else "Fresher / Entry-Level",
            "preferred_work_modes": pref.preferred_work_modes_json if pref else ["remote", "hybrid", "onsite"],
            "employment_types": pref.employment_types_json if pref else ["Full-time"],
            "salary_expectation": pref.salary_expectation if pref else None,
            "preferred_skills": pref.preferred_skills_json if pref else [],
            "locations": [
                {
                    "city_or_region": l.city_or_region,
                    "country": l.country,
                    "work_modes": l.work_modes_json,
                    "priority_order": l.priority_order,
                }
                for l in locs
            ],
            "roles": [
                {
                    "role_title": r.role_title,
                    "is_ai_suggested": r.is_ai_suggested,
                    "priority_rank": r.priority_rank,
                }
                for r in roles
            ],
        },
        "applications": [
            {
                "company_name": a.company_name,
                "job_title": a.job_title,
                "location": a.location,
                "work_mode": a.work_mode,
                "portal_key": a.portal_key,
                "job_url": a.job_url,
                "apply_url": a.apply_url,
                "job_dedupe_hash": a.job_dedupe_hash,
                "status": a.status,
                "confirmation_reference": a.confirmation_reference,
                "notes": a.notes,
                "applied_at": a.applied_at.isoformat() if a.applied_at else None,
            }
            for a in apps
        ],
        "saved_answers_count": len(answers),
        "company_sources": [
            {
                "company_name": c.company_name,
                "career_url": c.career_url,
                "ats_type": c.ats_type,
                "board_token": c.board_token,
            }
            for c in company_sources
        ],
        "user_settings": {
            "notification_preferences": user_settings.notification_preferences_json,
            "auto_apply_preferences": user_settings.auto_apply_preferences_json,
            "other_settings": user_settings.other_settings_json,
        },
        "automation_settings": {
            "llm_provider": auto_settings.llm_provider if auto_settings else "ollama",
            "min_match_score_to_apply": auto_settings.min_match_score_to_apply if auto_settings else 65,
            "max_applications_per_day": auto_settings.max_applications_per_day if auto_settings else 15,
        },
    }


def restore_user_backup_bundle(db: Session, *, user: User, bundle: dict[str, Any]) -> dict[str, int]:
    """Transactionally restore preferences, company sources, and settings from a backup bundle."""
    if not isinstance(bundle, dict) or "schema_version" not in bundle:
        raise ValueError("Invalid backup bundle format.")

    restored = {"locations": 0, "roles": 0, "company_sources": 0}
    prefs_data = bundle.get("job_preferences") or {}
    pref_row = db.scalar(select(JobPreference).where(JobPreference.user_id == user.id))
    if pref_row and prefs_data:
        dur = prefs_data.get("search_duration_days")
        if dur in (7, 14):
            pref_row.search_duration_days = dur
        if prefs_data.get("experience_level"):
            pref_row.experience_level = prefs_data["experience_level"]
        if isinstance(prefs_data.get("preferred_work_modes"), list):
            pref_row.preferred_work_modes_json = prefs_data["preferred_work_modes"]
        if isinstance(prefs_data.get("employment_types"), list):
            pref_row.employment_types_json = prefs_data["employment_types"]
        pref_row.salary_expectation = prefs_data.get("salary_expectation")
        if isinstance(prefs_data.get("preferred_skills"), list):
            pref_row.preferred_skills_json = prefs_data["preferred_skills"]

    existing_locs = {
        l.city_or_region.lower()
        for l in db.scalars(select(PreferredLocation).where(PreferredLocation.user_id == user.id)).all()
    }
    for loc in prefs_data.get("locations") or []:
        city = str(loc.get("city_or_region") or "").strip()
        if city and city.lower() not in existing_locs:
            db.add(
                PreferredLocation(
                    user_id=user.id,
                    city_or_region=city,
                    country=loc.get("country"),
                    work_modes_json=loc.get("work_modes") or ["hybrid"],
                    priority_order=int(loc.get("priority_order") or 1),
                )
            )
            existing_locs.add(city.lower())
            restored["locations"] += 1

    existing_roles = {
        r.role_title.lower()
        for r in db.scalars(select(PreferredRole).where(PreferredRole.user_id == user.id)).all()
    }
    for r in prefs_data.get("roles") or []:
        title = str(r.get("role_title") or "").strip()
        if title and title.lower() not in existing_roles:
            db.add(
                PreferredRole(
                    user_id=user.id,
                    role_title=title,
                    is_ai_suggested=bool(r.get("is_ai_suggested")),
                    priority_rank=int(r.get("priority_rank") or 1),
                )
            )
            existing_roles.add(title.lower())
            restored["roles"] += 1

    existing_companies = {
        c.company_name.lower()
        for c in db.scalars(select(CompanyCareerSource).where(CompanyCareerSource.user_id == user.id)).all()
    }
    for src in bundle.get("company_sources") or []:
        cname = str(src.get("company_name") or "").strip()
        if cname and cname.lower() not in existing_companies and src.get("career_url"):
            db.add(
                CompanyCareerSource(
                    user_id=user.id,
                    company_name=cname,
                    career_url=src["career_url"],
                    ats_type=src.get("ats_type") or "custom",
                    board_token=src.get("board_token"),
                )
            )
            existing_companies.add(cname.lower())
            restored["company_sources"] += 1

    us_data = bundle.get("user_settings") or {}
    if us_data:
        us_row = get_or_create_user_settings(db, user_id=user.id)
        if isinstance(us_data.get("notification_preferences"), dict):
            us_row.notification_preferences_json = us_data["notification_preferences"]
        if isinstance(us_data.get("auto_apply_preferences"), dict):
            us_row.auto_apply_preferences_json = us_data["auto_apply_preferences"]

    record_audit_log(
        db,
        user_id=user.id,
        action="backup_restored",
        entity_type="user",
        entity_id=user.id,
        details=restored,
    )
    record_activity(
        db,
        user_id=user.id,
        activity_type="backup_restored",
        description=f"Restored backup: {restored['locations']} locations, {restored['roles']} roles, {restored['company_sources']} company sources.",
    )
    db.commit()
    return restored
