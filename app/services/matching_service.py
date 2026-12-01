"""Job matching orchestration service scoring discovered vacancies against resume & preferences."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.job_matcher import evaluate_job_match
from app.core.enums import ApplicationStatus, MatchCategory
from app.models.job import Application, DiscoveredJob, JobMatch
from app.models.resume import CandidateProfile, Resume
from app.models.user import User
from app.services.auth_service import record_audit_log
from app.services.preference_service import list_user_locations, list_user_roles
from app.services.profile_service import parse_resume_to_profile
from app.services.resume_service import get_user_resume_or_raise, list_user_resumes


def _resolve_resume_and_profile(
    db: Session, *, user: User, resume_id: str | None = None
) -> tuple[Resume, CandidateProfile]:
    if resume_id:
        resume = get_user_resume_or_raise(db, user_id=user.id, resume_id=resume_id)
    else:
        resumes = list_user_resumes(db, user_id=user.id)
        if not resumes:
            raise ValueError("Upload a resume before running AI job matching.")
        resume = next((r for r in resumes if r.is_primary), resumes[0])

    profile = db.scalar(
        select(CandidateProfile).where(
            CandidateProfile.resume_id == resume.id,
            CandidateProfile.user_id == user.id,
        )
    )
    if profile is None:
        profile, _ = parse_resume_to_profile(db, user=user, resume_id=resume.id)
    return resume, profile


def run_job_matching_for_user(
    db: Session, *, user: User, resume_id: str | None = None
) -> list[JobMatch]:
    """Score all active discovered jobs for a user against their resume and preferences."""
    resume, profile = _resolve_resume_and_profile(db, user=user, resume_id=resume_id)
    roles = [r.role_title for r in list_user_roles(db, user_id=user.id) if r.is_active]
    pref_locs = [
        {
            "city_or_region": loc.city_or_region,
            "country": loc.country,
            "work_modes": loc.work_modes_json or [],
        }
        for loc in list_user_locations(db, user_id=user.id)
    ]

    jobs = list(
        db.scalars(
            select(DiscoveredJob).where(
                DiscoveredJob.user_id == user.id,
                DiscoveredJob.is_active.is_(True),
            )
        ).all()
    )
    if not jobs:
        return []

    existing_matches = {
        (m.job_id, m.resume_id): m
        for m in db.scalars(
            select(JobMatch).where(JobMatch.user_id == user.id, JobMatch.resume_id == resume.id)
        ).all()
    }
    existing_apps = {
        app.job_dedupe_hash: app
        for app in db.scalars(select(Application).where(Application.user_id == user.id)).all()
    }

    results: list[JobMatch] = []
    for job in jobs:
        eval_res = evaluate_job_match(
            resume_raw_text=resume.raw_text or "",
            candidate_skills=profile.skills_json or [],
            candidate_experience_years=profile.total_experience_years,
            candidate_education=profile.education_json or [],
            preferred_roles=roles or (profile.suggested_roles_json or []),
            preferred_locations=pref_locs,
            job_title=job.job_title,
            job_location=job.location,
            job_work_mode=job.work_mode,
            job_description=job.description_text,
            job_requirements=job.requirements_text,
            job_experience_required=job.experience_required,
            job_salary_text=job.salary_text,
        )

        match_row = existing_matches.get((job.id, resume.id))
        if match_row is None:
            match_row = JobMatch(
                user_id=user.id,
                job_id=job.id,
                resume_id=resume.id,
                match_score=eval_res.match_score,
                match_category=eval_res.match_category,
            )
            db.add(match_row)
            db.flush()

        match_row.match_score = eval_res.match_score
        match_row.match_category = eval_res.match_category
        match_row.eligibility_passed = eval_res.eligibility_passed
        match_row.eligibility_notes = eval_res.eligibility_notes
        match_row.score_breakdown_json = eval_res.score_breakdown
        match_row.match_reasons_json = eval_res.match_reasons
        match_row.missing_skills_json = eval_res.missing_skills
        results.append(match_row)

        # Ensure eligible matched vacancies appear in Application pipeline without duplicating
        if eval_res.eligibility_passed and eval_res.match_category != MatchCategory.NOT_SUITABLE.value:
            app_row = existing_apps.get(job.dedupe_hash)
            if app_row is None:
                app_row = Application(
                    user_id=user.id,
                    job_id=job.id,
                    resume_id=resume.id,
                    match_id=match_row.id,
                    job_dedupe_hash=job.dedupe_hash,
                    company_name=job.company_name,
                    job_title=job.job_title,
                    location=job.location,
                    work_mode=job.work_mode,
                    portal_key=job.portal_key,
                    job_url=job.job_url,
                    apply_url=job.apply_url,
                    match_score=eval_res.match_score,
                    vacancy_posted_at=job.posted_at,
                    status=ApplicationStatus.MATCHED.value,
                )
                db.add(app_row)
                existing_apps[job.dedupe_hash] = app_row
            elif app_row.status == ApplicationStatus.DISCOVERED.value:
                app_row.status = ApplicationStatus.MATCHED.value
                app_row.match_id = match_row.id
                app_row.match_score = eval_res.match_score

    record_audit_log(
        db,
        user_id=user.id,
        action="job_matching_completed",
        entity_type="job_match",
        details={"evaluated": len(results), "resume_id": resume.id},
    )
    db.commit()
    for m in results:
        db.refresh(m)
    results.sort(key=lambda m: (m.eligibility_passed, m.match_score), reverse=True)
    return results


def list_user_matches(
    db: Session, *, user_id: str, category: str | None = None
) -> list[tuple[JobMatch, DiscoveredJob]]:
    stmt = (
        select(JobMatch, DiscoveredJob)
        .join(DiscoveredJob, JobMatch.job_id == DiscoveredJob.id)
        .where(JobMatch.user_id == user_id)
    )
    if category:
        stmt = stmt.where(JobMatch.match_category == category)
    stmt = stmt.order_by(JobMatch.eligibility_passed.desc(), JobMatch.match_score.desc())
    return list(db.execute(stmt).all())
