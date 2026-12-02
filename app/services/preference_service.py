"""Three-question user preferences service (locations/modes, roles, 7/14-day duration)."""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ai.resume_parser import suggest_roles_from_skills
from app.models.preference import JobPreference, PreferredLocation, PreferredRole
from app.models.resume import CandidateProfile
from app.models.user import User
from app.services.auth_service import record_audit_log


ROLE_EQUIVALENTS: dict[str, list[str]] = {
    "ai/ml engineer": ["Machine Learning Engineer", "Applied AI Engineer", "Generative AI Engineer"],
    "machine learning engineer": ["AI/ML Engineer", "MLOps Engineer", "Applied Scientist"],
    "data analyst": ["Business Intelligence Analyst", "Product Analyst", "Analytics Engineer"],
    "python developer": ["Backend Python Developer", "Software Engineer - Python", "FastAPI Developer"],
    "data scientist": ["Applied Data Scientist", "Machine Learning Scientist", "Decision Scientist"],
    "junior ai developer": ["Associate AI Engineer", "AI Engineer Intern", "Junior ML Engineer"],
    "software developer": ["Software Engineer", "Backend Developer", "Application Developer"],
    "technical analyst": ["Systems Analyst", "Technical Business Analyst", "Solutions Analyst"],
}


def get_or_create_job_preference(db: Session, *, user_id: str) -> JobPreference:
    pref = db.scalar(select(JobPreference).where(JobPreference.user_id == user_id))
    if pref is None:
        pref = JobPreference(user_id=user_id, search_duration_days=7, setup_completed=False)
        db.add(pref)
        db.commit()
        db.refresh(pref)
    return pref


def get_ai_role_suggestions_for_user(db: Session, *, user_id: str) -> list[str]:
    """Aggregate AI-suggested roles and equivalent titles from the user's parsed profiles."""
    profiles = list(
        db.scalars(
            select(CandidateProfile)
            .where(CandidateProfile.user_id == user_id)
            .order_by(CandidateProfile.updated_at.desc())
        ).all()
    )
    suggestions: list[str] = []
    for profile in profiles:
        for role in profile.suggested_roles_json or []:
            if role not in suggestions:
                suggestions.append(role)
        for skill_role in suggest_roles_from_skills(profile.skills_json or []):
            if skill_role not in suggestions:
                suggestions.append(skill_role)

    # Expand with alternative industry job titles matching the candidate's actual roles
    expanded = list(suggestions)
    for role in suggestions:
        for alt in ROLE_EQUIVALENTS.get(role.lower(), []):
            if alt not in expanded:
                expanded.append(alt)

    if not expanded:
        expanded = [
            "AI/ML Engineer",
            "Machine Learning Engineer",
            "Python Developer",
            "Data Analyst",
            "Software Developer",
            "Technical Analyst",
        ]
    return expanded[:12]


def list_user_locations(db: Session, *, user_id: str) -> list[PreferredLocation]:
    return list(
        db.scalars(
            select(PreferredLocation)
            .where(PreferredLocation.user_id == user_id)
            .order_by(PreferredLocation.priority_order.asc(), PreferredLocation.created_at.asc())
        ).all()
    )


def add_user_location(
    db: Session,
    *,
    user_id: str,
    city_or_region: str,
    work_modes: list[str],
    state: str | None = None,
    country: str | None = None,
    priority_order: int = 1,
) -> PreferredLocation:
    if not work_modes:
        raise ValueError("At least one work mode (remote, hybrid, or onsite) is required.")
    loc = PreferredLocation(
        user_id=user_id,
        city_or_region=city_or_region.strip(),
        state=state.strip() if state else None,
        country=country.strip() if country else None,
        work_modes_json=list(dict.fromkeys(work_modes)),
        priority_order=priority_order,
    )
    db.add(loc)
    _recompute_setup_completed(db, user_id=user_id, pending_location=True)
    db.commit()
    db.refresh(loc)
    return loc


def update_user_location(
    db: Session,
    *,
    user_id: str,
    location_id: str,
    city_or_region: str | None = None,
    state: str | None = None,
    country: str | None = None,
    work_modes: list[str] | None = None,
    priority_order: int | None = None,
) -> PreferredLocation:
    loc = db.scalar(
        select(PreferredLocation).where(
            PreferredLocation.id == location_id,
            PreferredLocation.user_id == user_id,
        )
    )
    if loc is None:
        raise LookupError("Preferred location not found.")
    if city_or_region is not None:
        loc.city_or_region = city_or_region.strip()
    if state is not None:
        loc.state = state.strip() or None
    if country is not None:
        loc.country = country.strip() or None
    if work_modes is not None:
        if not work_modes:
            raise ValueError("At least one work mode is required.")
        loc.work_modes_json = list(dict.fromkeys(work_modes))
    if priority_order is not None:
        loc.priority_order = priority_order
    db.commit()
    db.refresh(loc)
    return loc


def delete_user_location(db: Session, *, user_id: str, location_id: str) -> None:
    loc = db.scalar(
        select(PreferredLocation).where(
            PreferredLocation.id == location_id,
            PreferredLocation.user_id == user_id,
        )
    )
    if loc is None:
        raise LookupError("Preferred location not found.")
    db.delete(loc)
    db.flush()
    _recompute_setup_completed(db, user_id=user_id)
    db.commit()


def list_user_roles(db: Session, *, user_id: str) -> list[PreferredRole]:
    return list(
        db.scalars(
            select(PreferredRole)
            .where(PreferredRole.user_id == user_id)
            .order_by(PreferredRole.priority_rank.asc(), PreferredRole.created_at.asc())
        ).all()
    )


def upsert_user_roles(
    db: Session,
    *,
    user_id: str,
    roles: list[dict],
) -> list[PreferredRole]:
    """Replace or save the user's prioritized list of preferred job roles."""
    if not roles:
        raise ValueError("Select or add at least one preferred job role.")

    db.execute(delete(PreferredRole).where(PreferredRole.user_id == user_id))
    seen_titles: set[str] = set()
    created: list[PreferredRole] = []
    for idx, item in enumerate(roles, start=1):
        title = item["role_title"].strip()
        key = title.lower()
        if not title or key in seen_titles:
            continue
        seen_titles.add(key)
        row = PreferredRole(
            user_id=user_id,
            role_title=title,
            is_ai_suggested=bool(item.get("is_ai_suggested", False)),
            priority_rank=int(item.get("priority_rank") or idx),
            is_active=bool(item.get("is_active", True)),
        )
        db.add(row)
        created.append(row)

    db.flush()
    _recompute_setup_completed(db, user_id=user_id)
    db.commit()
    for row in created:
        db.refresh(row)
    return created


def add_single_user_role(
    db: Session,
    *,
    user_id: str,
    role_title: str,
    is_ai_suggested: bool = False,
    priority_rank: int | None = None,
) -> PreferredRole:
    cleaned = role_title.strip()
    if not cleaned:
        raise ValueError("Role title cannot be empty.")
    existing = db.scalars(select(PreferredRole).where(PreferredRole.user_id == user_id)).all()
    for row in existing:
        if row.role_title.lower() == cleaned.lower():
            row.is_active = True
            if priority_rank is not None:
                row.priority_rank = priority_rank
            db.commit()
            db.refresh(row)
            return row

    rank = priority_rank or (len(existing) + 1)
    row = PreferredRole(
        user_id=user_id,
        role_title=cleaned,
        is_ai_suggested=is_ai_suggested,
        priority_rank=rank,
        is_active=True,
    )
    db.add(row)
    db.flush()
    _recompute_setup_completed(db, user_id=user_id)
    db.commit()
    db.refresh(row)
    return row


def delete_user_role(db: Session, *, user_id: str, role_id: str) -> None:
    row = db.scalar(
        select(PreferredRole).where(PreferredRole.id == role_id, PreferredRole.user_id == user_id)
    )
    if row is None:
        raise LookupError("Preferred role not found.")
    db.delete(row)
    db.flush()
    _recompute_setup_completed(db, user_id=user_id)
    db.commit()


def set_search_duration(db: Session, *, user_id: str, search_duration_days: int) -> JobPreference:
    if search_duration_days not in (7, 14):
        raise ValueError("Job search duration must be 7 days (Last 1 Week) or 14 days (Last 2 Weeks).")
    pref = get_or_create_job_preference(db, user_id=user_id)
    pref.search_duration_days = search_duration_days
    _recompute_setup_completed(db, user_id=user_id)
    db.commit()
    db.refresh(pref)
    return pref


def update_extended_preferences(
    db: Session,
    *,
    user_id: str,
    experience_level: str | None = None,
    preferred_work_modes: list[str] | None = None,
    employment_types: list[str] | None = None,
    salary_expectation: str | None = None,
    preferred_skills: list[str] | None = None,
) -> JobPreference:
    """Update Experience Level, Work Modes, Employment Type, Expected Salary, and Preferred Skills."""
    pref = get_or_create_job_preference(db, user_id=user_id)
    if experience_level is not None and experience_level.strip():
        pref.experience_level = experience_level.strip()
    if preferred_work_modes is not None:
        pref.preferred_work_modes_json = list(dict.fromkeys(preferred_work_modes))
    if employment_types is not None:
        pref.employment_types_json = list(dict.fromkeys(e.strip() for e in employment_types if e.strip()))
    if salary_expectation is not None:
        pref.salary_expectation = salary_expectation.strip() or None
    if preferred_skills is not None:
        pref.preferred_skills_json = list(dict.fromkeys(s.strip() for s in preferred_skills if s.strip()))
    _recompute_setup_completed(db, user_id=user_id)
    db.commit()
    db.refresh(pref)
    return pref


def save_complete_three_question_setup(
    db: Session,
    *,
    user: User,
    locations: list[dict],
    roles: list[dict],
    search_duration_days: int,
    experience_level: str | None = None,
    preferred_work_modes: list[str] | None = None,
    employment_types: list[str] | None = None,
    salary_expectation: str | None = None,
    preferred_skills: list[str] | None = None,
) -> JobPreference:
    """Save all 3 initial preference answers atomically and mark setup complete."""
    if search_duration_days not in (7, 14):
        raise ValueError("Job search duration must be 7 or 14 days.")
    if not locations:
        raise ValueError("Provide at least one preferred work location and work mode.")
    if not roles:
        raise ValueError("Provide at least one preferred job role.")

    db.execute(delete(PreferredLocation).where(PreferredLocation.user_id == user.id))
    for idx, loc in enumerate(locations, start=1):
        db.add(
            PreferredLocation(
                user_id=user.id,
                city_or_region=loc["city_or_region"].strip(),
                state=loc.get("state"),
                country=loc.get("country"),
                work_modes_json=list(dict.fromkeys(loc["work_modes"])),
                priority_order=int(loc.get("priority_order") or idx),
            )
        )

    db.execute(delete(PreferredRole).where(PreferredRole.user_id == user.id))
    seen_roles: set[str] = set()
    for idx, role in enumerate(roles, start=1):
        title = role["role_title"].strip()
        if not title or title.lower() in seen_roles:
            continue
        seen_roles.add(title.lower())
        db.add(
            PreferredRole(
                user_id=user.id,
                role_title=title,
                is_ai_suggested=bool(role.get("is_ai_suggested", False)),
                priority_rank=int(role.get("priority_rank") or idx),
                is_active=bool(role.get("is_active", True)),
            )
        )

    pref = get_or_create_job_preference(db, user_id=user.id)
    pref.search_duration_days = search_duration_days
    if experience_level is not None and experience_level.strip():
        pref.experience_level = experience_level.strip()
    if preferred_work_modes is not None:
        pref.preferred_work_modes_json = list(dict.fromkeys(preferred_work_modes))
    if employment_types is not None:
        pref.employment_types_json = list(dict.fromkeys(e.strip() for e in employment_types if e.strip()))
    if salary_expectation is not None:
        pref.salary_expectation = salary_expectation.strip() or None
    if preferred_skills is not None:
        pref.preferred_skills_json = list(dict.fromkeys(s.strip() for s in preferred_skills if s.strip()))
    pref.setup_completed = True

    record_audit_log(
        db,
        user_id=user.id,
        action="three_question_setup_completed",
        entity_type="job_preference",
        entity_id=pref.id,
        details={
            "locations_count": len(locations),
            "roles_count": len(seen_roles),
            "search_duration_days": search_duration_days,
        },
    )
    db.commit()
    db.refresh(pref)
    return pref


def _recompute_setup_completed(
    db: Session,
    *,
    user_id: str,
    pending_location: bool = False,
) -> None:
    pref = get_or_create_job_preference(db, user_id=user_id)
    loc_count = len(list_user_locations(db, user_id=user_id)) + (1 if pending_location else 0)
    active_roles = [r for r in list_user_roles(db, user_id=user_id) if r.is_active]
    pref.setup_completed = loc_count > 0 and len(active_roles) > 0 and pref.search_duration_days in (7, 14)
