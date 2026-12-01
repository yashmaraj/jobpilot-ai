"""Company career website connector parsing Schema.org JSON-LD JobPosting markup."""

import json
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from app.connectors.base import (
    BaseJobConnector,
    ConnectorSearchResult,
    JobSearchQuery,
    NormalizedJob,
    infer_work_mode,
    is_within_duration_and_active,
    matches_any_role,
    strip_html,
)
from app.core.enums import ApplyWorkflowType, PortalSupportLevel


def _parse_date(val: Any) -> datetime | None:
    if not val or not isinstance(val, str):
        return None
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def extract_jsonld_job_postings(
    html: str,
    *,
    company_name: str,
    career_url: str,
    portal_key: str = "company_career_page",
) -> list[NormalizedJob]:
    """Extract Schema.org JobPosting objects from a company career page HTML."""
    scripts = re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    jobs: list[NormalizedJob] = []

    def _walk(node: Any) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        if isinstance(node, dict):
            node_type = node.get("@type")
            if node_type == "JobPosting" or (isinstance(node_type, list) and "JobPosting" in node_type):
                found.append(node)
            for v in node.values():
                if isinstance(v, (dict, list)):
                    found.extend(_walk(v))
        elif isinstance(node, list):
            for item in node:
                found.extend(_walk(item))
        return found

    for raw_json in scripts:
        try:
            parsed = json.loads(raw_json.strip())
        except json.JSONDecodeError:
            continue
        for posting in _walk(parsed):
            title = str(posting.get("title") or "").strip()
            if not title:
                continue
            desc = strip_html(str(posting.get("description") or ""))
            org = posting.get("hiringOrganization") or {}
            org_name = str(org.get("name") or company_name).strip() if isinstance(org, dict) else company_name

            loc_data = posting.get("jobLocation")
            loc_str = "Unspecified"
            if isinstance(loc_data, dict):
                addr = loc_data.get("address") or {}
                if isinstance(addr, dict):
                    loc_str = ", ".join(
                        str(addr.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry") if addr.get(k)
                    ) or "Unspecified"
            elif isinstance(loc_data, list) and loc_data:
                addr = (loc_data[0] or {}).get("address") or {}
                if isinstance(addr, dict):
                    loc_str = ", ".join(
                        str(addr.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry") if addr.get(k)
                    ) or "Unspecified"

            if str(posting.get("jobLocationType") or "").upper() == "TELECOMMUTE":
                loc_str = f"{loc_str} (Remote)" if loc_str != "Unspecified" else "Remote"

            url = str(posting.get("url") or career_url)
            jobs.append(
                NormalizedJob(
                    portal_key=portal_key,
                    external_job_id=str(posting.get("identifier", {}).get("value") if isinstance(posting.get("identifier"), dict) else posting.get("identifier") or url),
                    company_name=org_name,
                    job_title=title,
                    location=loc_str,
                    work_mode=infer_work_mode(loc_str, title, desc),
                    description_text=desc or title,
                    job_url=url,
                    apply_url=url,
                    apply_type=ApplyWorkflowType.EXTERNAL_ATS.value,
                    posted_at=_parse_date(posting.get("datePosted")),
                    expires_at=_parse_date(posting.get("validThrough")),
                )
            )
    return jobs


class CompanyCareerPageConnector(BaseJobConnector):
    portal_key = "company_career_page"
    display_name = "Company Career Websites"
    support_level = PortalSupportLevel.PERMITTED_AUTOMATION.value

    def search_jobs(self, query: JobSearchQuery) -> ConnectorSearchResult:
        pages = [s for s in query.company_sources if s.get("ats_type") == "custom" and s.get("career_url")]
        if not pages:
            return ConnectorSearchResult(
                portal_key=self.portal_key,
                display_name=self.display_name,
                support_level=self.support_level,
                status="ok",
                note="No custom company career pages configured.",
            )

        collected: list[NormalizedJob] = []
        errors: list[str] = []
        with httpx.Client(timeout=12.0, follow_redirects=True) as client:
            for site in pages:
                company_name = site["company_name"]
                career_url = site["career_url"]
                try:
                    resp = client.get(career_url, headers={"User-Agent": "JobPilotAI/1.0 (Compliant Career Discovery)"})
                    resp.raise_for_status()
                    extracted = extract_jsonld_job_postings(
                        resp.text,
                        company_name=company_name,
                        career_url=career_url,
                    )
                except Exception as exc:
                    errors.append(f"{company_name}: {exc}")
                    continue

                for job in extracted:
                    if not matches_any_role(job.job_title, job.description_text, query.roles):
                        continue
                    if not is_within_duration_and_active(
                        posted_at=job.posted_at,
                        expires_at=job.expires_at,
                        is_active=job.is_active,
                        duration_days=query.duration_days,
                    ):
                        continue
                    collected.append(job)

        note = f"Crawled {len(pages)} custom company career page(s)."
        if errors:
            note += f" Warnings: {'; '.join(errors[:3])}"
        return ConnectorSearchResult(
            portal_key=self.portal_key,
            display_name=self.display_name,
            support_level=self.support_level,
            status="ok",
            jobs=collected,
            note=note,
        )
