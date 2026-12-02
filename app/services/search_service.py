"""Ordered multi-source job discovery (Primary 6 first, then Secondary), deduplication & import."""

from datetime import datetime, timezone

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.ai.job_matcher import extract_job_skills, extract_required_experience_years
from app.automation.form_inspector import detect_anti_bot_or_auth_block
from app.connectors.base import (
    ConnectorSearchResult,
    JobSearchQuery,
    compute_job_dedupe_hash,
    infer_employment_type,
    infer_work_mode,
    is_within_duration_and_active,
)
from app.connectors.career_page_connector import extract_jsonld_job_postings
from app.connectors.registry import (
    PRIMARY_PORTAL_ORDER,
    SECONDARY_PORTAL_ORDER,
    get_all_connectors,
)
from app.core.enums import SearchRunStatus, SourceTier
from app.models.job import Application, DiscoveredJob, JobMatch, SavedJob, SearchRun
from app.models.portal import CompanyCareerSource, PortalConfig
from app.models.user import User
from app.services.auth_service import record_audit_log
from app.services.duplicate_service import (
    evaluate_duplicate_against_history,
    record_activity,
    refresh_duplicate_flags_for_user,
)
from app.services.preference_service import (
    get_or_create_job_preference,
    list_user_locations,
    list_user_roles,
)
from app.services.resume_service import list_user_resumes

PRIMARY_RANK_MAP: dict[str, int] = {
    "naukri": 1,
    "indeed": 2,
    "wellfound": 3,
    "ziprecruiter": 4,
    "linkedin": 5,
    "company_career_page": 6,
    "greenhouse": 6,
    "lever": 6,
    "ashby": 6,
    "smartrecruiters": 6,
}


def list_company_sources_for_user(db: Session, *, user_id: str) -> list[CompanyCareerSource]:
    """List global and user-specific active company career boards."""
    return list(
        db.scalars(
            select(CompanyCareerSource)
            .where(
                CompanyCareerSource.is_active.is_(True),
                or_(
                    CompanyCareerSource.user_id.is_(None),
                    CompanyCareerSource.user_id == user_id,
                ),
            )
            .order_by(CompanyCareerSource.company_name.asc())
        ).all()
    )


def add_company_career_source(
    db: Session,
    *,
    user_id: str,
    company_name: str,
    career_url: str,
    ats_type: str,
    board_token: str | None = None,
    company_sector: str | None = None,
) -> CompanyCareerSource:
    """Add a company career website or ATS board."""
    if ats_type != "custom" and not (board_token or "").strip():
        raise ValueError(f"board_token is required for {ats_type} company boards.")
    source = CompanyCareerSource(
        user_id=user_id,
        company_name=company_name.strip(),
        company_sector=company_sector.strip() if company_sector else None,
        career_url=career_url.strip(),
        ats_type=ats_type,
        board_token=board_token.strip() if board_token else None,
        is_active=True,
    )
    db.add(source)
    db.commit()
    db.refresh(source)
    return source


def delete_company_career_source(db: Session, *, user_id: str, source_id: str) -> None:
    source = db.scalar(
        select(CompanyCareerSource).where(
            CompanyCareerSource.id == source_id,
            CompanyCareerSource.user_id == user_id,
        )
    )
    if source is None:
        raise LookupError("Company career source not found.")
    db.delete(source)
    db.commit()


def _resolve_order_keys(connectors: dict, enabled_portals: set[str], portal_keys: list[str] | None) -> list[str]:
    """Guarantee Primary 1..6 always precede Secondary sources regardless of input order."""
    rank_lookup = {k: i for i, k in enumerate([*PRIMARY_PORTAL_ORDER, *SECONDARY_PORTAL_ORDER])}
    if portal_keys:
        candidates = [k for k in portal_keys if k in connectors]
    else:
        candidates = [k for k in connectors if (not enabled_portals or k in enabled_portals)]
    return sorted(candidates, key=lambda k: rank_lookup.get(k, 999))


def execute_job_search(
    db: Session,
    *,
    user: User,
    resume_id: str | None = None,
    portal_keys: list[str] | None = None,
) -> SearchRun:
    """Execute Primary (1..6) then Secondary job search, deduplicating & checking applied history."""
    pref = get_or_create_job_preference(db, user_id=user.id)
    locations = list_user_locations(db, user_id=user.id)
    roles = [r.role_title for r in list_user_roles(db, user_id=user.id) if r.is_active]

    if not roles:
        raise ValueError("Please add at least one preferred job role in Job Preferences before searching.")

    if resume_id is None:
        resumes = list_user_resumes(db, user_id=user.id)
        primary = next((r for r in resumes if r.is_primary), None) or (resumes[0] if resumes else None)
        resume_id = primary.id if primary else None

    work_modes = sorted(
        {m for loc in locations for m in (loc.work_modes_json or [])}
        | set(pref.preferred_work_modes_json or [])
    )
    loc_names = [loc.city_or_region for loc in locations]
    company_sources = [
        {
            "company_name": s.company_name,
            "career_url": s.career_url,
            "ats_type": s.ats_type,
            "board_token": s.board_token,
        }
        for s in list_company_sources_for_user(db, user_id=user.id)
    ]

    filters_snapshot = {
        "roles": roles,
        "locations": loc_names,
        "work_modes": work_modes,
        "experience_level": pref.experience_level,
        "employment_types": pref.employment_types_json or ["Full-time"],
        "salary_expectation": pref.salary_expectation,
        "duration_days": pref.search_duration_days,
    }

    run = SearchRun(
        user_id=user.id,
        resume_id=resume_id,
        status=SearchRunStatus.RUNNING.value,
        duration_days=pref.search_duration_days,
        search_filters_json=filters_snapshot,
    )
    db.add(run)
    db.flush()

    query = JobSearchQuery(
        roles=roles,
        locations=loc_names,
        work_modes=work_modes,
        duration_days=pref.search_duration_days,
        experience_level=pref.experience_level,
        employment_types=pref.employment_types_json or ["Full-time"],
        company_sources=company_sources,
    )

    connectors = get_all_connectors()
    enabled_portals = {
        p.portal_key
        for p in db.scalars(select(PortalConfig).where(PortalConfig.is_globally_enabled.is_(True))).all()
    }
    target_keys = _resolve_order_keys(connectors, enabled_portals, portal_keys)

    existing_jobs = {
        j.dedupe_hash: j
        for j in db.scalars(select(DiscoveredJob).where(DiscoveredJob.user_id == user.id)).all()
    }
    existing_apps = list(db.scalars(select(Application).where(Application.user_id == user.id)).all())

    total_new = 0
    duplicates_skipped = 0
    sources_summary: dict[str, dict] = {}

    for key in target_keys:
        connector = connectors[key]
        result: ConnectorSearchResult = connector.search_jobs(query)
        is_primary = key in PRIMARY_RANK_MAP
        source_tier = SourceTier.PRIMARY.value if is_primary else SourceTier.SECONDARY.value
        source_rank = PRIMARY_RANK_MAP.get(key, getattr(connector, "source_rank", 15))
        added_from_source = 0
        dups_from_source = 0

        for item in result.jobs:
            if not is_within_duration_and_active(
                posted_at=item.posted_at,
                expires_at=item.expires_at,
                is_active=item.is_active,
                duration_days=pref.search_duration_days,
            ):
                continue

            dedupe_hash = compute_job_dedupe_hash(
                item.company_name,
                item.job_title,
                item.location,
                item.external_job_id,
                item.apply_url,
            )
            if dedupe_hash in existing_jobs:
                duplicates_skipped += 1
                dups_from_source += 1
                continue

            dup_check = evaluate_duplicate_against_history(
                company_name=item.company_name,
                job_title=item.job_title,
                job_url=item.job_url,
                dedupe_hash=dedupe_hash,
                external_job_id=item.external_job_id,
                portal_key=item.portal_key,
                existing_apps=existing_apps,
            )

            min_yrs, is_fresher = extract_required_experience_years(
                f"{item.experience_required or ''} {item.job_title} {item.description_text}"
            )
            exp_req_text = item.experience_required or (
                "Fresher / Entry-Level" if is_fresher else (f"{min_yrs}+ years" if min_yrs is not None else "Not Available")
            )
            emp_type = item.employment_type or infer_employment_type(item.job_title, item.description_text)
            req_skills = item.required_skills or extract_job_skills(
                f"{item.job_title}\n{item.description_text}\n{item.requirements_text or ''}"
            )

            new_job = DiscoveredJob(
                user_id=user.id,
                search_run_id=run.id,
                portal_key=item.portal_key,
                source_tier=source_tier,
                source_rank=source_rank,
                external_job_id=item.external_job_id,
                dedupe_hash=dedupe_hash,
                company_name=item.company_name,
                job_title=item.job_title,
                location=item.location,
                work_mode=item.work_mode or infer_work_mode(item.location, item.job_title, item.description_text),
                employment_type=emp_type,
                salary_text=item.salary_text,
                experience_required=exp_req_text,
                description_text=item.description_text,
                requirements_text=item.requirements_text,
                required_skills_json=req_skills,
                job_url=item.job_url,
                apply_url=item.apply_url,
                apply_type=item.apply_type,
                verification_status="verified_active",
                selected_for_apply=False,
                duplicate_status=dup_check.duplicate_status,
                duplicate_review_required=dup_check.review_required,
                posted_at=item.posted_at,
                expires_at=item.expires_at,
                is_active=item.is_active,
            )
            db.add(new_job)
            existing_jobs[dedupe_hash] = new_job
            total_new += 1
            added_from_source += 1

        sources_summary[key] = {
            "display_name": result.display_name,
            "support_level": result.support_level,
            "source_tier": source_tier,
            "source_rank": source_rank,
            "search_url": getattr(result, "search_url", None),
            "status": result.status,
            "discovered": added_from_source,
            "duplicates_skipped": dups_from_source,
            "note": result.note,
        }

    refresh_duplicate_flags_for_user(db, user_id=user.id)

    run.status = SearchRunStatus.COMPLETED.value
    run.total_discovered = total_new
    run.total_duplicates_skipped = duplicates_skipped
    run.sources_summary_json = sources_summary
    run.completed_at = datetime.now(timezone.utc)

    record_audit_log(
        db,
        user_id=user.id,
        action="job_search_completed",
        entity_type="search_run",
        entity_id=run.id,
        details={
            "duration_days": pref.search_duration_days,
            "total_discovered": total_new,
            "duplicates_skipped": duplicates_skipped,
        },
    )
    record_activity(
        db,
        user_id=user.id,
        activity_type="job_search",
        description=f"Searched primary & secondary sources: {total_new} new active vacancies, {duplicates_skipped} duplicates skipped.",
    )
    db.commit()
    db.refresh(run)
    return run


def import_direct_job_url(
    db: Session,
    *,
    user: User,
    job_url: str,
    portal_key: str = "company_career_page",
    company_name: str | None = None,
    job_title: str | None = None,
    location: str | None = None,
    work_mode: str | None = None,
    employment_type: str | None = None,
    salary_text: str | None = None,
    experience_required: str | None = None,
    description_text: str | None = None,
) -> DiscoveredJob:
    """Import a verified job posting URL (fetching JSON-LD when public, or saving user-provided metadata)."""
    fetched_title = job_title
    fetched_company = company_name
    fetched_location = location
    fetched_desc = description_text
    verification_status = "verified_active"

    if job_url.startswith(("http://", "https://")) and not (fetched_title and fetched_company):
        try:
            with httpx.Client(timeout=8.0, follow_redirects=True) as client:
                resp = client.get(job_url, headers={"User-Agent": "Mozilla/5.0 (compatible; JobPilotAI/1.0)"})
                if resp.status_code == 200 and not detect_anti_bot_or_auth_block(resp.text):
                    extracted = extract_jsonld_job_postings(
                        resp.text,
                        company_name=company_name or "Company",
                        career_url=job_url,
                        portal_key=portal_key,
                    )
                    if extracted:
                        first = extracted[0]
                        fetched_title = fetched_title or first.job_title
                        fetched_company = fetched_company or first.company_name
                        fetched_location = fetched_location or first.location
                        fetched_desc = fetched_desc or first.description_text
        except Exception:
            verification_status = "manual_review"

    final_company = (fetched_company or "").strip()
    final_title = (fetched_title or "").strip()
    if not final_company or not final_title:
        raise ValueError(
            "Could not automatically extract company and job title from that URL (portal may require login). Please enter Company Name and Job Title."
        )

    final_loc = (fetched_location or "Not Available").strip()
    final_desc = (fetched_desc or final_title).strip()
    dedupe_hash = compute_job_dedupe_hash(final_company, final_title, final_loc, None, job_url)

    existing = db.scalar(
        select(DiscoveredJob).where(DiscoveredJob.user_id == user.id, DiscoveredJob.dedupe_hash == dedupe_hash)
    )
    if existing is not None:
        return existing

    existing_apps = list(db.scalars(select(Application).where(Application.user_id == user.id)).all())
    dup = evaluate_duplicate_against_history(
        company_name=final_company,
        job_title=final_title,
        job_url=job_url,
        dedupe_hash=dedupe_hash,
        external_job_id=None,
        portal_key=portal_key,
        existing_apps=existing_apps,
    )

    is_primary = portal_key in PRIMARY_RANK_MAP
    job = DiscoveredJob(
        user_id=user.id,
        portal_key=portal_key,
        source_tier=SourceTier.PRIMARY.value if is_primary else SourceTier.SECONDARY.value,
        source_rank=PRIMARY_RANK_MAP.get(portal_key, 15),
        dedupe_hash=dedupe_hash,
        company_name=final_company,
        job_title=final_title,
        location=final_loc,
        work_mode=work_mode or infer_work_mode(final_loc, final_title, final_desc),
        employment_type=employment_type or infer_employment_type(final_title, final_desc),
        salary_text=salary_text,
        experience_required=experience_required or "Not Available",
        description_text=final_desc,
        required_skills_json=extract_job_skills(f"{final_title}\n{final_desc}"),
        job_url=job_url,
        apply_url=job_url,
        apply_type="manual_only",
        verification_status=verification_status,
        duplicate_status=dup.duplicate_status,
        duplicate_review_required=dup.review_required,
        is_active=True,
    )
    db.add(job)
    record_activity(
        db,
        user_id=user.id,
        activity_type="job_imported",
        description=f"Imported {final_title} at {final_company} ({portal_key}).",
    )
    db.commit()
    db.refresh(job)
    return job


def set_jobs_selection(db: Session, *, user_id: str, job_ids: list[str], selected: bool) -> int:
    """Persist checkbox selection in centralized DB, blocking Already Applied jobs from selection."""
    if not job_ids:
        return 0
    jobs = list(
        db.scalars(
            select(DiscoveredJob).where(
                DiscoveredJob.user_id == user_id,
                DiscoveredJob.id.in_(job_ids),
            )
        ).all()
    )
    updated = 0
    for job in jobs:
        if selected and job.duplicate_status == "already_applied":
            job.selected_for_apply = False
            continue
        job.selected_for_apply = selected
        updated += 1
    db.commit()
    return updated


def toggle_saved_job(db: Session, *, user_id: str, job_id: str, save: bool = True) -> bool:
    job = db.scalar(select(DiscoveredJob).where(DiscoveredJob.id == job_id, DiscoveredJob.user_id == user_id))
    if job is None:
        raise LookupError("Job not found.")
    existing = db.scalar(
        select(SavedJob).where(SavedJob.user_id == user_id, SavedJob.job_id == job_id)
    )
    if save and existing is None:
        db.add(SavedJob(user_id=user_id, job_id=job_id))
        db.commit()
        return True
    if not save and existing is not None:
        db.delete(existing)
        db.commit()
        return False
    return existing is not None


def list_unified_jobs_for_user(
    db: Session,
    *,
    user_id: str,
    q: str | None = None,
    source_tier: str | None = None,
    portal: str | None = None,
    work_mode: str | None = None,
    employment_type: str | None = None,
    only_saved: bool = False,
    hide_already_applied: bool = False,
    sort_by: str = "priority",
) -> list[dict]:
    """Return unified job rows joined with AI Match Score, Application Status, and Saved state."""
    jobs = list(
        db.scalars(
            select(DiscoveredJob).where(DiscoveredJob.user_id == user_id)
        ).all()
    )
    matches_by_job: dict[str, JobMatch] = {}
    for m in db.scalars(
        select(JobMatch).where(JobMatch.user_id == user_id).order_by(JobMatch.created_at.desc())
    ).all():
        matches_by_job.setdefault(m.job_id, m)

    apps_by_hash: dict[str, Application] = {
        a.job_dedupe_hash: a
        for a in db.scalars(select(Application).where(Application.user_id == user_id)).all()
    }
    saved_ids = set(db.scalars(select(SavedJob.job_id).where(SavedJob.user_id == user_id)).all())

    rows: list[dict] = []
    q_low = (q or "").strip().lower()
    for job in jobs:
        if q_low and q_low not in f"{job.company_name} {job.job_title} {job.location}".lower():
            continue
        if source_tier and job.source_tier != source_tier:
            continue
        if portal and job.portal_key != portal:
            continue
        if work_mode and job.work_mode != work_mode:
            continue
        if employment_type and job.employment_type != employment_type:
            continue
        if only_saved and job.id not in saved_ids:
            continue
        if hide_already_applied and job.duplicate_status == "already_applied":
            continue

        match = matches_by_job.get(job.id)
        app = apps_by_hash.get(job.dedupe_hash)
        app_status = (
            "Already Applied"
            if job.duplicate_status == "already_applied"
            else (app.status if app else "Not Applied")
        )
        rows.append(
            {
                "job": job,
                "match_score": match.match_score if match else None,
                "match_category": match.match_category if match else None,
                "eligibility_passed": match.eligibility_passed if match else True,
                "application_status": app_status,
                "is_saved": job.id in saved_ids,
            }
        )

    if sort_by == "score":
        rows.sort(key=lambda r: (r["match_score"] or 0.0), reverse=True)
    elif sort_by == "recent":
        rows.sort(key=lambda r: r["job"].discovered_at, reverse=True)
    else:
        # Default: Primary (1..6) before Secondary, then highest match score
        rows.sort(key=lambda r: (r["job"].source_rank, -(r["match_score"] or 0.0)))
    return rows


def list_user_discovered_jobs(db: Session, *, user_id: str, limit: int = 100) -> list[DiscoveredJob]:
    return list(
        db.scalars(
            select(DiscoveredJob)
            .where(DiscoveredJob.user_id == user_id)
            .order_by(DiscoveredJob.source_rank.asc(), DiscoveredJob.discovered_at.desc())
            .limit(limit)
        ).all()
    )


def list_user_search_runs(db: Session, *, user_id: str, limit: int = 20) -> list[SearchRun]:
    return list(
        db.scalars(
            select(SearchRun)
            .where(SearchRun.user_id == user_id)
            .order_by(SearchRun.started_at.desc())
            .limit(limit)
        ).all()
    )
