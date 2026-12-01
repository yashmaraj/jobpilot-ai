"""Official public ATS board connectors: Greenhouse, Lever, Ashby, and SmartRecruiters."""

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


def _parse_iso_datetime(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        cleaned = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _parse_epoch_ms(value: Any) -> datetime | None:
    if not isinstance(value, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)
    except (ValueError, OSError):
        return None


class GreenhouseConnector(BaseJobConnector):
    portal_key = "greenhouse"
    display_name = "Greenhouse ATS"
    support_level = PortalSupportLevel.API_SUPPORTED.value

    def search_jobs(self, query: JobSearchQuery) -> ConnectorSearchResult:
        boards = [s for s in query.company_sources if s.get("ats_type") == "greenhouse" and s.get("board_token")]
        if not boards:
            return ConnectorSearchResult(
                portal_key=self.portal_key,
                display_name=self.display_name,
                support_level=self.support_level,
                status="ok",
                note="No Greenhouse company boards configured.",
            )

        collected: list[NormalizedJob] = []
        errors: list[str] = []
        with httpx.Client(timeout=12.0) as client:
            for board in boards:
                token = board["board_token"]
                company_name = board["company_name"]
                url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
                try:
                    resp = client.get(url, params={"content": "true"})
                    resp.raise_for_status()
                    payload = resp.json()
                except Exception as exc:
                    errors.append(f"{company_name}: {exc}")
                    continue

                for item in payload.get("jobs", []):
                    title = str(item.get("title") or "").strip()
                    desc = strip_html(str(item.get("content") or ""))
                    if not matches_any_role(title, desc, query.roles):
                        continue
                    loc = str((item.get("location") or {}).get("name") or "Unspecified")
                    posted_at = _parse_iso_datetime(item.get("updated_at") or item.get("first_published"))
                    if not is_within_duration_and_active(
                        posted_at=posted_at,
                        expires_at=None,
                        is_active=True,
                        duration_days=query.duration_days,
                    ):
                        continue
                    job_url = str(item.get("absolute_url") or "")
                    collected.append(
                        NormalizedJob(
                            portal_key=self.portal_key,
                            external_job_id=str(item.get("id") or ""),
                            company_name=company_name,
                            job_title=title,
                            location=loc,
                            work_mode=infer_work_mode(loc, title, desc),
                            description_text=desc or title,
                            job_url=job_url,
                            apply_url=f"{job_url}#app" if job_url else "",
                            apply_type=ApplyWorkflowType.EXTERNAL_ATS.value,
                            posted_at=posted_at,
                        )
                    )

        note = f"Searched {len(boards)} Greenhouse board(s)."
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


class LeverConnector(BaseJobConnector):
    portal_key = "lever"
    display_name = "Lever ATS"
    support_level = PortalSupportLevel.API_SUPPORTED.value

    def search_jobs(self, query: JobSearchQuery) -> ConnectorSearchResult:
        boards = [s for s in query.company_sources if s.get("ats_type") == "lever" and s.get("board_token")]
        if not boards:
            return ConnectorSearchResult(
                portal_key=self.portal_key,
                display_name=self.display_name,
                support_level=self.support_level,
                status="ok",
                note="No Lever company boards configured.",
            )

        collected: list[NormalizedJob] = []
        errors: list[str] = []
        with httpx.Client(timeout=12.0) as client:
            for board in boards:
                slug = board["board_token"]
                company_name = board["company_name"]
                url = f"https://api.lever.co/v0/postings/{slug}"
                try:
                    resp = client.get(url, params={"mode": "json"})
                    resp.raise_for_status()
                    postings = resp.json()
                except Exception as exc:
                    errors.append(f"{company_name}: {exc}")
                    continue

                for item in postings if isinstance(postings, list) else []:
                    title = str(item.get("text") or "").strip()
                    desc = strip_html(str(item.get("descriptionPlain") or item.get("description") or ""))
                    if not matches_any_role(title, desc, query.roles):
                        continue
                    cats = item.get("categories") or {}
                    loc = str(cats.get("location") or "Unspecified")
                    posted_at = _parse_epoch_ms(item.get("createdAt"))
                    if not is_within_duration_and_active(
                        posted_at=posted_at,
                        expires_at=None,
                        is_active=True,
                        duration_days=query.duration_days,
                    ):
                        continue
                    hosted_url = str(item.get("hostedUrl") or "")
                    apply_url = str(item.get("applyUrl") or hosted_url)
                    workplace_type = str(item.get("workplaceType") or "")
                    collected.append(
                        NormalizedJob(
                            portal_key=self.portal_key,
                            external_job_id=str(item.get("id") or ""),
                            company_name=company_name,
                            job_title=title,
                            location=loc,
                            work_mode=infer_work_mode(f"{loc} {workplace_type}", title, desc),
                            description_text=desc or title,
                            job_url=hosted_url,
                            apply_url=apply_url,
                            apply_type=ApplyWorkflowType.EXTERNAL_ATS.value,
                            posted_at=posted_at,
                        )
                    )

        note = f"Searched {len(boards)} Lever board(s)."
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


class AshbyConnector(BaseJobConnector):
    portal_key = "ashby"
    display_name = "Ashby ATS"
    support_level = PortalSupportLevel.API_SUPPORTED.value

    def search_jobs(self, query: JobSearchQuery) -> ConnectorSearchResult:
        boards = [s for s in query.company_sources if s.get("ats_type") == "ashby" and s.get("board_token")]
        if not boards:
            return ConnectorSearchResult(
                portal_key=self.portal_key,
                display_name=self.display_name,
                support_level=self.support_level,
                status="ok",
                note="No Ashby company boards configured.",
            )

        collected: list[NormalizedJob] = []
        errors: list[str] = []
        with httpx.Client(timeout=12.0) as client:
            for board in boards:
                token = board["board_token"]
                company_name = board["company_name"]
                url = f"https://api.ashbyhq.com/posting-api/job-board/{token}"
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                    payload = resp.json()
                except Exception as exc:
                    errors.append(f"{company_name}: {exc}")
                    continue

                for item in payload.get("jobs", []):
                    title = str(item.get("title") or "").strip()
                    desc = strip_html(str(item.get("descriptionPlain") or item.get("descriptionHtml") or ""))
                    if not matches_any_role(title, desc, query.roles):
                        continue
                    loc = str(item.get("location") or "Unspecified")
                    posted_at = _parse_iso_datetime(item.get("publishedAt"))
                    is_listed = bool(item.get("isListed", True))
                    if not is_within_duration_and_active(
                        posted_at=posted_at,
                        expires_at=None,
                        is_active=is_listed,
                        duration_days=query.duration_days,
                    ):
                        continue
                    job_url = str(item.get("jobUrl") or "")
                    apply_url = str(item.get("applyUrl") or job_url)
                    is_remote = item.get("isRemote")
                    loc_hint = f"{loc} {'remote' if is_remote else ''}"
                    collected.append(
                        NormalizedJob(
                            portal_key=self.portal_key,
                            external_job_id=str(item.get("id") or ""),
                            company_name=company_name,
                            job_title=title,
                            location=loc,
                            work_mode=infer_work_mode(loc_hint, title, desc),
                            description_text=desc or title,
                            job_url=job_url,
                            apply_url=apply_url,
                            apply_type=ApplyWorkflowType.EXTERNAL_ATS.value,
                            posted_at=posted_at,
                        )
                    )

        note = f"Searched {len(boards)} Ashby board(s)."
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


class SmartRecruitersConnector(BaseJobConnector):
    portal_key = "smartrecruiters"
    display_name = "SmartRecruiters"
    support_level = PortalSupportLevel.API_SUPPORTED.value

    def search_jobs(self, query: JobSearchQuery) -> ConnectorSearchResult:
        boards = [
            s for s in query.company_sources if s.get("ats_type") == "smartrecruiters" and s.get("board_token")
        ]
        if not boards:
            return ConnectorSearchResult(
                portal_key=self.portal_key,
                display_name=self.display_name,
                support_level=self.support_level,
                status="ok",
                note="No SmartRecruiters boards configured.",
            )

        collected: list[NormalizedJob] = []
        errors: list[str] = []
        with httpx.Client(timeout=12.0) as client:
            for board in boards:
                company_id = board["board_token"]
                company_name = board["company_name"]
                url = f"https://api.smartrecruiters.com/v1/companies/{company_id}/postings"
                try:
                    resp = client.get(url, params={"limit": 50})
                    resp.raise_for_status()
                    payload = resp.json()
                except Exception as exc:
                    errors.append(f"{company_name}: {exc}")
                    continue

                for item in payload.get("content", []):
                    title = str(item.get("name") or "").strip()
                    if not matches_any_role(title, "", query.roles):
                        continue
                    loc_obj = item.get("location") or {}
                    loc = ", ".join(
                        p for p in [loc_obj.get("city"), loc_obj.get("country")] if p
                    ) or "Unspecified"
                    if loc_obj.get("remote"):
                        loc = f"{loc} (Remote)"
                    posted_at = _parse_iso_datetime(item.get("releasedDate"))
                    if not is_within_duration_and_active(
                        posted_at=posted_at,
                        expires_at=None,
                        is_active=True,
                        duration_days=query.duration_days,
                    ):
                        continue
                    posting_id = str(item.get("id") or "")
                    ref_url = f"https://jobs.smartrecruiters.com/{company_id}/{posting_id}"
                    collected.append(
                        NormalizedJob(
                            portal_key=self.portal_key,
                            external_job_id=posting_id,
                            company_name=company_name,
                            job_title=title,
                            location=loc,
                            work_mode=infer_work_mode(loc, title, ""),
                            description_text=title,
                            job_url=ref_url,
                            apply_url=ref_url,
                            apply_type=ApplyWorkflowType.MANUAL_ONLY.value,
                            posted_at=posted_at,
                        )
                    )

        note = f"Searched {len(boards)} SmartRecruiters board(s)."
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
