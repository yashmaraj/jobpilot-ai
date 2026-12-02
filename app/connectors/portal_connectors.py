"""Compliant Primary (1-6) and Secondary job portal connectors with honest anti-bot handling."""

import re
from urllib.parse import quote_plus

import httpx

from app.automation.form_inspector import detect_anti_bot_or_auth_block
from app.connectors.base import (
    BaseJobConnector,
    ConnectorSearchResult,
    JobSearchQuery,
    NormalizedJob,
    infer_employment_type,
    infer_work_mode,
    is_within_duration_and_active,
    matches_any_role,
    strip_html,
)
from app.connectors.career_page_connector import extract_jsonld_job_postings
from app.core.enums import ApplyWorkflowType, PortalSupportLevel, SourceTier


def _build_portal_search_url(portal_key: str, role: str, location: str) -> str:
    q = quote_plus(role or "AI ML Engineer")
    loc = quote_plus(location or "India")
    role_slug = re.sub(r"[^a-z0-9]+", "-", (role or "software-developer").lower()).strip("-")
    loc_slug = re.sub(r"[^a-z0-9]+", "-", (location or "india").lower()).strip("-")
    urls = {
        "naukri": f"https://www.naukri.com/{role_slug}-jobs-in-{loc_slug}",
        "indeed": f"https://in.indeed.com/jobs?q={q}&l={loc}",
        "wellfound": f"https://wellfound.com/role/l/{role_slug}/{loc_slug}",
        "ziprecruiter": f"https://www.ziprecruiter.com/jobs-search?search={q}&location={loc}",
        "linkedin": f"https://www.linkedin.com/jobs/search/?keywords={q}&location={loc}",
        "foundit": f"https://www.foundit.in/srp/results?query={q}&locations={loc}",
        "glassdoor": f"https://www.glassdoor.co.in/Job/jobs.htm?sc.keyword={q}",
        "shine": f"https://www.shine.com/job-search/{role_slug}-jobs-in-{loc_slug}",
        "cutshort": f"https://cutshort.io/jobs/{role_slug}-jobs",
        "instahyre": f"https://www.instahyre.com/search-jobs/?job_functions={q}",
        "hirist": f"https://www.hirist.tech/search/{role_slug}.html",
        "freshersworld": f"https://www.freshersworld.com/jobs/jobsearch/{role_slug}-jobs-in-{loc_slug}",
        "internshala": f"https://internshala.com/jobs/{role_slug}-jobs/",
    }
    return urls.get(portal_key, "")


def _parse_linkedin_guest_cards(html: str, *, role_list: list[str], duration_days: int) -> list[NormalizedJob]:
    """Parse LinkedIn's public unauthenticated guest job-search fragment when accessible."""
    cards = re.findall(r'<div[^>]+class="[^"]*base-card[^"]*"[^>]*>(.*?)</li>', html, flags=re.I | re.S)
    jobs: list[NormalizedJob] = []
    for card in cards[:15]:
        title_m = re.search(r'class="[^"]*base-search-card__title[^"]*"[^>]*>(.*?)</', card, flags=re.I | re.S)
        comp_m = re.search(r'class="[^"]*base-search-card__subtitle[^"]*"[^>]*>(.*?)</', card, flags=re.I | re.S)
        loc_m = re.search(r'class="[^"]*job-search-card__location[^"]*"[^>]*>(.*?)</', card, flags=re.I | re.S)
        link_m = re.search(r'href="(https://[^"]*linkedin\.com/jobs/view/[^"?]+)', card, flags=re.I)
        if not (title_m and link_m):
            continue
        title = strip_html(title_m.group(1))
        company = strip_html(comp_m.group(1)) if comp_m else "Unknown"
        location = strip_html(loc_m.group(1)) if loc_m else "Not Available"
        url = link_m.group(1)
        if not matches_any_role(title, "", role_list):
            continue
        jobs.append(
            NormalizedJob(
                portal_key="linkedin",
                external_job_id=url.rstrip("/").split("-")[-1],
                company_name=company,
                job_title=title,
                location=location,
                work_mode=infer_work_mode(location, title, ""),
                employment_type=infer_employment_type(title, ""),
                description_text=f"{title} at {company} ({location})",
                job_url=url,
                apply_url=url,
                apply_type=ApplyWorkflowType.MANUAL_ONLY.value,
                source_tier=SourceTier.PRIMARY.value,
                source_rank=5,
            )
        )
    return jobs


class CompliantPortalConnector(BaseJobConnector):
    """Performs 1-2 targeted compliant public searches per portal; stops cleanly on auth/CAPTCHA."""

    def __init__(
        self,
        *,
        portal_key: str,
        display_name: str,
        support_level: str,
        source_tier: str,
        source_rank: int,
        reason: str,
    ) -> None:
        self.portal_key = portal_key
        self.display_name = display_name
        self.support_level = support_level
        self.source_tier = source_tier
        self.source_rank = source_rank
        self.reason = reason

    def search_jobs(self, query: JobSearchQuery | None) -> ConnectorSearchResult:
        q_roles = (query.roles if query else None) or []
        q_locs = (query.locations if query else None) or []
        q_days = query.duration_days if query else 7
        role = q_roles[0] if q_roles else "AI ML Engineer"
        location = q_locs[0] if q_locs else "India"
        search_url = _build_portal_search_url(self.portal_key, role, location)

        if self.support_level == PortalSupportLevel.UNAVAILABLE.value:
            return ConnectorSearchResult(
                portal_key=self.portal_key,
                display_name=self.display_name,
                support_level=self.support_level,
                source_tier=self.source_tier,
                source_rank=self.source_rank,
                search_url=search_url,
                status="unavailable",
                jobs=[],
                note=self.reason,
            )

        if query is None:
            return ConnectorSearchResult(
                portal_key=self.portal_key,
                display_name=self.display_name,
                support_level=self.support_level,
                source_tier=self.source_tier,
                source_rank=self.source_rank,
                search_url=search_url,
                status="skipped_auth_required",
                jobs=[],
                note=self.reason,
            )

        # Try targeted public fetch (up to 2 role queries) without bypassing auth/CAPTCHA
        collected: list[NormalizedJob] = []
        blocked_reason: str | None = None
        targets = q_roles[:2] if q_roles else [role]

        try:
            with httpx.Client(timeout=6.0, follow_redirects=True) as client:
                for target_role in targets:
                    if self.portal_key == "linkedin":
                        probe_url = (
                            f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
                            f"?keywords={quote_plus(target_role)}&location={quote_plus(location)}"
                        )
                    else:
                        probe_url = _build_portal_search_url(self.portal_key, target_role, location)

                    if not probe_url:
                        continue
                    resp = client.get(
                        probe_url,
                        headers={"User-Agent": "Mozilla/5.0 (compatible; JobPilotAI/1.0)"},
                    )
                    if resp.status_code in (401, 403, 429, 999):
                        blocked_reason = f"Portal returned HTTP {resp.status_code} ({self.reason})."
                        break
                    html = resp.text or ""
                    gate = detect_anti_bot_or_auth_block(html)
                    if gate:
                        blocked_reason = gate
                        break

                    if self.portal_key == "linkedin":
                        found = _parse_linkedin_guest_cards(
                            html, role_list=query.roles, duration_days=query.duration_days
                        )
                    else:
                        found = extract_jsonld_job_postings(
                            html,
                            company_name=self.display_name,
                            career_url=probe_url,
                            portal_key=self.portal_key,
                        )
                        for j in found:
                            j.source_tier = self.source_tier
                            j.source_rank = self.source_rank
                            j.apply_type = ApplyWorkflowType.MANUAL_ONLY.value
                    for job in found:
                        if matches_any_role(job.job_title, job.description_text, query.roles) and is_within_duration_and_active(
                            posted_at=job.posted_at,
                            expires_at=job.expires_at,
                            is_active=job.is_active,
                            duration_days=query.duration_days,
                        ):
                            collected.append(job)
        except Exception as exc:
            blocked_reason = f"Network/access check stopped cleanly: {exc}"

        if collected:
            return ConnectorSearchResult(
                portal_key=self.portal_key,
                display_name=self.display_name,
                support_level=self.support_level,
                source_tier=self.source_tier,
                source_rank=self.source_rank,
                search_url=search_url,
                status="ok",
                jobs=collected,
                note=f"Found {len(collected)} active posting(s) via public {self.display_name} search.",
            )

        return ConnectorSearchResult(
            portal_key=self.portal_key,
            display_name=self.display_name,
            support_level=self.support_level,
            source_tier=self.source_tier,
            source_rank=self.source_rank,
            search_url=search_url,
            status="skipped_auth_required" if blocked_reason else "ok",
            jobs=[],
            note=blocked_reason or f"{self.reason} Direct search link ready.",
        )


def build_primary_portal_connectors() -> list[BaseJobConnector]:
    """Primary sources #1-#5 in exact priority order (before #6 Company Career Websites)."""
    return [
        CompliantPortalConnector(
            portal_key="naukri",
            display_name="Naukri",
            support_level=PortalSupportLevel.REQUIRES_USER_AUTH.value,
            source_tier=SourceTier.PRIMARY.value,
            source_rank=1,
            reason="Naukri protects search/apply with login/OTP/anti-bot controls; manual review or URL import supported.",
        ),
        CompliantPortalConnector(
            portal_key="indeed",
            display_name="Indeed",
            support_level=PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value,
            source_tier=SourceTier.PRIMARY.value,
            source_rank=2,
            reason="Indeed protects listings with Cloudflare/anti-bot checks; open direct search link or import posting URL.",
        ),
        CompliantPortalConnector(
            portal_key="wellfound",
            display_name="Wellfound",
            support_level=PortalSupportLevel.REQUIRES_USER_AUTH.value,
            source_tier=SourceTier.PRIMARY.value,
            source_rank=3,
            reason="Wellfound requires an authenticated session; open direct search link or import posting URL.",
        ),
        CompliantPortalConnector(
            portal_key="ziprecruiter",
            display_name="ZipRecruiter",
            support_level=PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value,
            source_tier=SourceTier.PRIMARY.value,
            source_rank=4,
            reason="ZipRecruiter checks browser verification on automated requests; direct search link ready.",
        ),
        CompliantPortalConnector(
            portal_key="linkedin",
            display_name="LinkedIn",
            support_level=PortalSupportLevel.REQUIRES_USER_AUTH.value,
            source_tier=SourceTier.PRIMARY.value,
            source_rank=5,
            reason="LinkedIn restricts automated logins/apply; public guest search checked without bypassing auth.",
        ),
    ]


def build_secondary_portal_connectors() -> list[BaseJobConnector]:
    """Secondary job portals that supplement (never outrank) the 6 primary sources."""
    specs = [
        ("foundit", "Foundit", PortalSupportLevel.REQUIRES_USER_AUTH.value, "Requires Foundit session; manual apply."),
        ("glassdoor", "Glassdoor", PortalSupportLevel.UNAVAILABLE.value, "Protected by anti-bot and login walls."),
        ("shine", "Shine", PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value, "Manual portal login required."),
        ("cutshort", "Cutshort", PortalSupportLevel.REQUIRES_USER_AUTH.value, "Requires OTP login; manual apply."),
        ("instahyre", "Instahyre", PortalSupportLevel.REQUIRES_USER_AUTH.value, "Requires candidate login; manual apply."),
        ("hirist", "Hirist", PortalSupportLevel.REQUIRES_USER_AUTH.value, "Requires Hirist login; manual apply."),
        ("freshersworld", "Freshersworld", PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value, "Manual portal action required."),
        ("internshala", "Internshala", PortalSupportLevel.REQUIRES_USER_AUTH.value, "Protected by login/CAPTCHA; manual action required."),
        ("workday", "Workday", PortalSupportLevel.REQUIRES_USER_AUTH.value, "Per-company Workday login required."),
        ("icims", "iCIMS", PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value, "Per-company login required."),
    ]
    return [
        CompliantPortalConnector(
            portal_key=k,
            display_name=name,
            support_level=level,
            source_tier=SourceTier.SECONDARY.value,
            source_rank=10 + idx,
            reason=note,
        )
        for idx, (k, name, level, note) in enumerate(specs)
    ]
