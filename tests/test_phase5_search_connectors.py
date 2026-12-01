"""Phase 5 verification tests: modular connectors, JSON-LD career parsing, date filter, dedupe."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from app.connectors.base import (
    ConnectorSearchResult,
    NormalizedJob,
    compute_job_dedupe_hash,
    is_within_duration_and_active,
)
from app.connectors.career_page_connector import extract_jsonld_job_postings
from app.connectors.restricted_portals import build_restricted_connectors
from app.core.enums import PortalSupportLevel
from app.services.auth_service import register_user
from app.services.preference_service import save_complete_three_question_setup
from app.services.search_service import (
    add_company_career_source,
    delete_company_career_source,
    execute_job_search,
    list_user_discovered_jobs,
)
from app.web.routes import templates


def test_active_duration_and_expiration_filter() -> None:
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    recent = now - timedelta(days=3)
    old_10d = now - timedelta(days=10)
    expired = now - timedelta(days=1)

    assert is_within_duration_and_active(
        posted_at=recent, expires_at=None, is_active=True, duration_days=7, now=now
    ) is True
    assert is_within_duration_and_active(
        posted_at=old_10d, expires_at=None, is_active=True, duration_days=7, now=now
    ) is False
    assert is_within_duration_and_active(
        posted_at=old_10d, expires_at=None, is_active=True, duration_days=14, now=now
    ) is True
    assert is_within_duration_and_active(
        posted_at=recent, expires_at=expired, is_active=True, duration_days=14, now=now
    ) is False
    assert is_within_duration_and_active(
        posted_at=recent, expires_at=None, is_active=False, duration_days=14, now=now
    ) is False


def test_jsonld_company_career_page_extraction() -> None:
    html = """
    <html><head>
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "JobPosting",
      "title": "AI/ML Engineer",
      "description": "<p>Build LLM and RAG pipelines in Python.</p>",
      "datePosted": "2026-11-28T10:00:00Z",
      "jobLocationType": "TELECOMMUTE",
      "hiringOrganization": {"@type": "Organization", "name": "NovaAI"},
      "jobLocation": {"@type": "Place", "address": {"addressLocality": "Chennai", "addressCountry": "India"}},
      "url": "https://novaai.example/careers/aiml-1"
    }
    </script>
    </head><body></body></html>
    """
    jobs = extract_jsonld_job_postings(
        html, company_name="NovaAI", career_url="https://novaai.example/careers"
    )
    assert len(jobs) == 1
    assert jobs[0].company_name == "NovaAI"
    assert jobs[0].job_title == "AI/ML Engineer"
    assert jobs[0].work_mode == "remote"
    assert "Chennai" in jobs[0].location


def test_restricted_portals_report_honest_status() -> None:
    restricted = {c.portal_key: c for c in build_restricted_connectors()}
    assert restricted["glassdoor"].support_level == PortalSupportLevel.UNAVAILABLE.value
    assert restricted["linkedin"].support_level == PortalSupportLevel.REQUIRES_USER_AUTH.value
    res = restricted["naukri"].search_jobs(query=None)  # type: ignore[arg-type]
    assert res.status == "skipped_auth_required"
    assert res.jobs == []


def test_search_execution_deduplication_and_isolation(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    u1, _ = register_user(db_session, email="s1@example.com", password="StrongPassword123", full_name="S1")
    u2, _ = register_user(db_session, email="s2@example.com", password="StrongPassword123", full_name="S2")

    save_complete_three_question_setup(
        db_session,
        user=u1,
        locations=[{"city_or_region": "Chennai", "work_modes": ["hybrid", "remote"]}],
        roles=[{"role_title": "AI/ML Engineer", "is_ai_suggested": True, "priority_rank": 1}],
        search_duration_days=7,
    )

    src = add_company_career_source(
        db_session,
        user_id=u1.id,
        company_name="CustomML",
        career_url="https://customml.example/jobs",
        ats_type="custom",
    )
    with pytest.raises(LookupError):
        delete_company_career_source(db_session, user_id=u2.id, source_id=src.id)

    now = datetime.now(timezone.utc)

    class FakeGreenhouse:
        portal_key = "greenhouse"
        display_name = "Greenhouse ATS"
        support_level = PortalSupportLevel.API_SUPPORTED.value

        def search_jobs(self, _query):
            return ConnectorSearchResult(
                portal_key="greenhouse",
                display_name="Greenhouse ATS",
                support_level=self.support_level,
                status="ok",
                jobs=[
                    NormalizedJob(
                        portal_key="greenhouse",
                        external_job_id="gh-1",
                        company_name="Acme AI",
                        job_title="AI/ML Engineer",
                        location="Chennai",
                        work_mode="hybrid",
                        description_text="Python PyTorch LLM FastAPI",
                        job_url="https://boards.greenhouse.io/acme/jobs/1",
                        apply_url="https://boards.greenhouse.io/acme/jobs/1#app",
                        posted_at=now - timedelta(days=2),
                    ),
                    # Expired/old job (12 days ago > 7-day window) should be filtered out
                    NormalizedJob(
                        portal_key="greenhouse",
                        external_job_id="gh-old",
                        company_name="Acme AI",
                        job_title="AI/ML Engineer",
                        location="Bangalore",
                        work_mode="onsite",
                        description_text="Old posting",
                        job_url="https://boards.greenhouse.io/acme/jobs/2",
                        apply_url="https://boards.greenhouse.io/acme/jobs/2#app",
                        posted_at=now - timedelta(days=12),
                    ),
                ],
                note="Mocked Greenhouse",
            )

    monkeypatch.setattr(
        "app.services.search_service.get_all_connectors",
        lambda: {"greenhouse": FakeGreenhouse()},
    )

    run1 = execute_job_search(db_session, user=u1, portal_keys=["greenhouse"])
    assert run1.total_discovered == 1
    assert run1.total_duplicates_skipped == 0
    assert len(list_user_discovered_jobs(db_session, user_id=u1.id)) == 1
    assert list_user_discovered_jobs(db_session, user_id=u2.id) == []

    # Second search run skips exact duplicate
    run2 = execute_job_search(db_session, user=u1, portal_keys=["greenhouse"])
    assert run2.total_discovered == 0
    assert run2.total_duplicates_skipped == 1

    # Verify dedupe hash normalizes case/spacing
    assert compute_job_dedupe_hash("Acme AI", "AI/ML Engineer", "Chennai") == compute_job_dedupe_hash(
        "  acme  ai ", "ai/ml engineer", "chennai"
    )

    templates.get_template("search.html")
