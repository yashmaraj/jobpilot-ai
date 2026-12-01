"""Multi-source job discovery, company career board management, and deduplication service."""

from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.connectors.base import (
    ConnectorSearchResult,
    JobSearchQuery,
    compute_job_dedupe_hash,
    is_within_duration_and_active,
)
from app.connectors.registry import get_all_connectors
from app.core.enums import SearchRunStatus
from app.models.job import DiscoveredJob, SearchRun
from app.models.portal import CompanyCareerSource, PortalConfig
from app.models.user import User
from app.services.auth_service import record_audit_log
from app.services.preference_service import (
    get_or_create_job_preference,
    list_user_locations,
    list_user_roles,
)
from app.services.resume_service import list_user_resumes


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
    """Add a company career website or ATS board (Greenhouse/Lever/Ashby/SmartRecruiters/custom)."""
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


def execute_job_search(
    db: Session,
    *,
    user: User,
    resume_id: str | None = None,
    portal_keys: list[str] | None = None,
) -> SearchRun:
    """Run multi-source job discovery respecting preferences, 7/14-day window, and deduplication."""
    pref = get_or_create_job_preference(db, user_id=user.id)
    locations = list_user_locations(db, user_id=user.id)
    roles = [r.role_title for r in list_user_roles(db, user_id=user.id) if r.is_active]

    if not roles:
        raise ValueError("Please add at least one preferred job role in Question 2 before searching.")

    if resume_id is None:
        resumes = list_user_resumes(db, user_id=user.id)
        primary = next((r for r in resumes if r.is_primary), None) or (resumes[0] if resumes else None)
        resume_id = primary.id if primary else None

    work_modes = sorted({m for loc in locations for m in (loc.work_modes_json or [])})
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

    run = SearchRun(
        user_id=user.id,
        resume_id=resume_id,
        status=SearchRunStatus.RUNNING.value,
        duration_days=pref.search_duration_days,
    )
    db.add(run)
    db.flush()

    query = JobSearchQuery(
        roles=roles,
        locations=loc_names,
        work_modes=work_modes,
        duration_days=pref.search_duration_days,
        company_sources=company_sources,
    )

    connectors = get_all_connectors()
    enabled_portals = {
        p.portal_key
        for p in db.scalars(select(PortalConfig).where(PortalConfig.is_globally_enabled.is_(True))).all()
    }
    target_keys = (
        [k for k in portal_keys if k in connectors]
        if portal_keys
        else [k for k in connectors if (not enabled_portals or k in enabled_portals)]
    )

    existing_hashes = set(
        db.scalars(select(DiscoveredJob.dedupe_hash).where(DiscoveredJob.user_id == user.id)).all()
    )

    total_new = 0
    duplicates_skipped = 0
    sources_summary: dict[str, dict] = {}

    for key in target_keys:
        connector = connectors[key]
        result: ConnectorSearchResult = connector.search_jobs(query)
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
            if dedupe_hash in existing_hashes:
                duplicates_skipped += 1
                dups_from_source += 1
                continue

            existing_hashes.add(dedupe_hash)
            db.add(
                DiscoveredJob(
                    user_id=user.id,
                    search_run_id=run.id,
                    portal_key=item.portal_key,
                    external_job_id=item.external_job_id,
                    dedupe_hash=dedupe_hash,
                    company_name=item.company_name,
                    job_title=item.job_title,
                    location=item.location,
                    work_mode=item.work_mode,
                    salary_text=item.salary_text,
                    experience_required=item.experience_required,
                    description_text=item.description_text,
                    requirements_text=item.requirements_text,
                    job_url=item.job_url,
                    apply_url=item.apply_url,
                    apply_type=item.apply_type,
                    posted_at=item.posted_at,
                    expires_at=item.expires_at,
                    is_active=item.is_active,
                )
            )
            total_new += 1
            added_from_source += 1

        sources_summary[key] = {
            "display_name": result.display_name,
            "support_level": result.support_level,
            "status": result.status,
            "discovered": added_from_source,
            "duplicates_skipped": dups_from_source,
            "note": result.note,
        }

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
    db.commit()
    db.refresh(run)
    return run


def list_user_discovered_jobs(db: Session, *, user_id: str, limit: int = 100) -> list[DiscoveredJob]:
    return list(
        db.scalars(
            select(DiscoveredJob)
            .where(DiscoveredJob.user_id == user_id)
            .order_by(DiscoveredJob.discovered_at.desc())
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
