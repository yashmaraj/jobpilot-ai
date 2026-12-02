"""Public open job feed connector (Remotive public API for remote tech roles)."""

from datetime import datetime, timezone

import httpx

from app.connectors.base import (
    BaseJobConnector,
    ConnectorSearchResult,
    JobSearchQuery,
    NormalizedJob,
    is_within_duration_and_active,
    matches_any_role,
    strip_html,
)
from app.core.enums import ApplyWorkflowType, PortalSupportLevel, WorkMode


class RemotivePublicFeedConnector(BaseJobConnector):
    portal_key = "remotive_remoteok_public"
    display_name = "Public Remote & Tech Feeds"
    support_level = PortalSupportLevel.API_SUPPORTED.value
    source_tier = "secondary"
    source_rank = 20

    def search_jobs(self, query: JobSearchQuery) -> ConnectorSearchResult:
        # Only query remote public feeds if user accepts remote work (or hasn't restricted modes)
        if query.work_modes and WorkMode.REMOTE.value not in query.work_modes:
            return ConnectorSearchResult(
                portal_key=self.portal_key,
                display_name=self.display_name,
                support_level=self.support_level,
                source_tier=self.source_tier,
                source_rank=self.source_rank,
                status="ok",
                note="Skipped remote-only public feed because user did not select Remote work mode.",
            )

        collected: list[NormalizedJob] = []
        search_terms = query.roles[:2] if query.roles else ["python"]
        errors: list[str] = []

        with httpx.Client(timeout=12.0) as client:
            for term in search_terms:
                try:
                    resp = client.get("https://remotive.com/api/remote-jobs", params={"search": term, "limit": 25})
                    resp.raise_for_status()
                    data = resp.json()
                except Exception as exc:
                    errors.append(str(exc))
                    continue

                for item in data.get("jobs", []):
                    title = str(item.get("title") or "").strip()
                    desc = strip_html(str(item.get("description") or ""))
                    if not matches_any_role(title, desc, query.roles):
                        continue
                    pub_str = str(item.get("publication_date") or "")
                    posted_at = None
                    if pub_str:
                        try:
                            posted_at = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                            if posted_at.tzinfo is None:
                                posted_at = posted_at.replace(tzinfo=timezone.utc)
                        except ValueError:
                            posted_at = None
                    if not is_within_duration_and_active(
                        posted_at=posted_at,
                        expires_at=None,
                        is_active=True,
                        duration_days=query.duration_days,
                    ):
                        continue
                    url = str(item.get("url") or "")
                    collected.append(
                        NormalizedJob(
                            portal_key=self.portal_key,
                            external_job_id=str(item.get("id") or ""),
                            company_name=str(item.get("company_name") or "Unknown"),
                            job_title=title,
                            location=str(item.get("candidate_required_location") or "Remote"),
                            work_mode=WorkMode.REMOTE.value,
                            salary_text=str(item.get("salary") or "") or None,
                            description_text=desc or title,
                            job_url=url,
                            apply_url=url,
                            apply_type=ApplyWorkflowType.MANUAL_ONLY.value,
                            source_tier=self.source_tier,
                            source_rank=self.source_rank,
                            posted_at=posted_at,
                        )
                    )

        note = "Queried Remotive public API."
        if errors:
            note += f" Network warnings: {'; '.join(errors[:2])}"
        return ConnectorSearchResult(
            portal_key=self.portal_key,
            display_name=self.display_name,
            support_level=self.support_level,
            source_tier=self.source_tier,
            source_rank=self.source_rank,
            status="ok",
            jobs=collected,
            note=note,
        )
