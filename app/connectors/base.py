"""Base connector interfaces, normalized job DTO, deduplication, and date/mode helpers."""

import hashlib
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.core.enums import ApplyWorkflowType, PortalSupportLevel, WorkMode


@dataclass
class JobSearchQuery:
    roles: list[str]
    locations: list[str]
    work_modes: list[str]
    duration_days: int = 7
    experience_level: str = "Fresher / Entry-Level"
    employment_types: list[str] = field(default_factory=lambda: ["Full-time"])
    company_sources: list[dict] = field(default_factory=list)


@dataclass
class NormalizedJob:
    portal_key: str
    external_job_id: str | None
    company_name: str
    job_title: str
    location: str
    work_mode: str
    description_text: str
    job_url: str
    apply_url: str
    apply_type: str = ApplyWorkflowType.EXTERNAL_ATS.value
    source_tier: str = "primary"
    source_rank: int = 6
    employment_type: str = "Full-time"
    required_skills: list[str] = field(default_factory=list)
    requirements_text: str | None = None
    salary_text: str | None = None
    experience_required: str | None = None
    posted_at: datetime | None = None
    expires_at: datetime | None = None
    is_active: bool = True


@dataclass
class ConnectorSearchResult:
    portal_key: str
    display_name: str
    support_level: str
    status: str  # ok | skipped_auth_required | unavailable | error
    source_tier: str = "primary"
    source_rank: int = 6
    search_url: str | None = None
    jobs: list[NormalizedJob] = field(default_factory=list)
    note: str = ""


def _normalize_token(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def compute_job_dedupe_hash(
    company_name: str,
    job_title: str,
    location: str,
    external_job_id: str | None = None,
    apply_url: str | None = None,
) -> str:
    """Deterministic SHA-256 hash to prevent duplicate vacancies and duplicate applications."""
    norm_company = _normalize_token(company_name)
    norm_title = _normalize_token(job_title)
    norm_loc = _normalize_token(location)
    # Use company + title + location as canonical vacancy identity across mirrors
    canonical = f"{norm_company}|{norm_title}|{norm_loc}"
    if not norm_company or not norm_title:
        canonical = f"{canonical}|{external_job_id or apply_url or ''}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def infer_work_mode(location_text: str, title: str = "", description: str = "") -> str:
    """Infer Remote / Hybrid / On-site from job metadata."""
    combined = f"{location_text} {title}".lower()
    if re.search(r"\b(remote|work from home|wfh|distributed|anywhere)\b", combined):
        return WorkMode.REMOTE.value
    if re.search(r"\bhybrid\b", combined):
        return WorkMode.HYBRID.value

    desc_head = (description or "")[:800].lower()
    if re.search(r"\bhybrid\b", desc_head):
        return WorkMode.HYBRID.value
    if re.search(r"\b(fully remote|100% remote|remote-first)\b", desc_head):
        return WorkMode.REMOTE.value
    if location_text.strip() and location_text.strip().lower() not in {"unknown", "n/a"}:
        return WorkMode.ONSITE.value
    return WorkMode.UNKNOWN.value


def is_within_duration_and_active(
    *,
    posted_at: datetime | None,
    expires_at: datetime | None,
    is_active: bool,
    duration_days: int,
    now: datetime | None = None,
) -> bool:
    """Return True only if vacancy is active, un-expired, and within the 7/14-day window."""
    if not is_active:
        return False
    ref_now = now or datetime.now(timezone.utc)
    if expires_at is not None:
        exp = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
        if exp < ref_now:
            return False
    if posted_at is not None:
        posted = posted_at if posted_at.tzinfo else posted_at.replace(tzinfo=timezone.utc)
        cutoff = ref_now - timedelta(days=duration_days)
        if posted < cutoff:
            return False
    return True


def infer_employment_type(title: str, description: str = "") -> str:
    combined = f"{title} {(description or '')[:500]}".lower()
    if re.search(r"\b(intern|internship|trainee)\b", combined):
        return "Internship"
    if re.search(r"\b(contract|freelance|consultant|part[- ]time)\b", combined):
        return "Contract"
    return "Full-time"


def strip_html(raw_html: str) -> str:
    """Remove HTML tags cleanly for readable plain-text job descriptions."""
    if not raw_html:
        return ""
    no_tags = re.sub(r"<[^>]+>", " ", raw_html)
    return re.sub(r"\s+", " ", no_tags).strip()


def matches_any_role(job_title: str, description: str, target_roles: list[str]) -> bool:
    """Lightweight keyword check so connectors return relevant roles rather than every job on a board."""
    if not target_roles:
        return True
    title_low = job_title.lower()
    for role in target_roles:
        tokens = [t for t in _normalize_token(role).split() if len(t) > 1 and t not in {"and", "or", "of", "the"}]
        if not tokens:
            continue
        if all(tok in title_low for tok in tokens):
            return True
        if any(tok in title_low for tok in tokens if len(tok) >= 4):
            return True
    return False


class BaseJobConnector(ABC):
    """Abstract connector implemented by all supported ATS, career page, and portal adapters."""

    portal_key: str = ""
    display_name: str = ""
    support_level: str = PortalSupportLevel.API_SUPPORTED.value

    @abstractmethod
    def search_jobs(self, query: JobSearchQuery) -> ConnectorSearchResult:
        """Fetch active vacancies matching the query parameters."""
