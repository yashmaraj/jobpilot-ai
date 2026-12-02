"""Comprehensive end-to-end verification tests for the upgraded JobPilot AI platform."""

import io
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from docx import Document
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.ai.resume_parser import parse_resume_deterministic
from app.automation.autofill_engine import SubmissionResult
from app.connectors.base import ConnectorSearchResult, NormalizedJob
from app.connectors.registry import PRIMARY_PORTAL_ORDER, get_ordered_connectors
from app.core.config import get_settings
from app.core.enums import ApplicationStatus, AutoApplyBatchStatus, PortalSupportLevel
from app.models import ActivityLog, Application, ApplicationAnswer, AutoApplyLog, SavedJob
from app.services.application_service import (
    control_auto_apply_batch,
    get_auto_apply_queue_summary,
    retry_failed_applications,
    start_sequential_auto_apply_batch,
    update_application_status,
)
from app.services.auth_service import authenticate_user, register_user
from app.services.backup_service import export_user_backup_bundle, restore_user_backup_bundle
from app.services.dashboard_service import get_dashboard_overview, list_application_history
from app.services.missing_info_service import answer_missing_info_request, list_missing_info_requests
from app.services.preference_service import save_complete_three_question_setup
from app.services.profile_service import parse_resume_to_profile, update_user_profile
from app.services.resume_service import create_resume_from_upload
from app.services.search_service import (
    execute_job_search,
    list_unified_jobs_for_user,
    set_jobs_selection,
    toggle_saved_job,
)
from app.web.routes import templates


def _make_docx(text: str) -> bytes:
    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_dir", tmp_path / "storage")
    settings.ensure_directories()


def test_all_12_centralized_tables_and_ordered_sources(db_session: Session) -> None:
    inspector = inspect(db_session.bind)
    tables = set(inspector.get_table_names())
    required_tables = {
        "users",
        "candidate_profiles",
        "resumes",
        "job_preferences",
        "search_runs",
        "discovered_jobs",
        "saved_jobs",
        "applications",
        "application_answers",
        "auto_apply_logs",
        "auto_apply_batches",
        "user_settings",
        "activity_logs",
    }
    assert required_tables.issubset(tables)

    ordered = [c.portal_key for c in get_ordered_connectors()]
    # Verify exact Primary 6 order precedes Secondary sources
    assert ordered[:6] == ["naukri", "indeed", "wellfound", "ziprecruiter", "linkedin", "company_career_page"]
    assert ordered.index("company_career_page") < ordered.index("foundit")
    assert ordered.index("linkedin") < ordered.index("glassdoor")
    assert set(PRIMARY_PORTAL_ORDER[:6]).issubset(set(ordered[:6]))


def test_improved_resume_parser_accuracy_and_zero_fabrication() -> None:
    raw = """
    YASHMA AAI & Machine Learning Engineer
    +91 9600349653 | yashmaraj412000@gmail.com
    Summary
    Aspiring AI & ML Engineer skilled in Python, SQL, PyTorch, RAG, Ollama.
    Professional Experience
    App Developer | Shara Technovate | September 2026 – Present
    • Built AI chatbot features using JavaScript and Google Apps Script.
    Technical Skills
    Programming: Python, SQL
    Libraries & Frameworks: Pandas, NumPy, Scikit-learn, PyTorch
    Tools & Platforms: Streamlit, GitHub, AWS SageMaker, MySQL, Ollama
    Projects
    LLM-Powered Analytics Assistant with RAG
    • Built an AI analytics assistant using LLaMA 3, Ollama, RAG, SQL, and FAISS.
    Education
    Bharath Institute of Higher Education and Research (BIHER)
    Bachelor of Technology (Agricultural Biotechnology) | CGPA: 8.7/10
    Certifications
    Artificial Intelligence and Machine Learning (AIML)
    GUVI Geek Network Private Limited | Grade A | May 2026
    """
    parsed = parse_resume_deterministic(raw)
    assert parsed["full_name"] == "YASHMA A"
    assert parsed["email"] == "yashmaraj412000@gmail.com"
    assert parsed["location"] is None  # Never invented
    assert parsed["graduation_year"] is None  # Never invented
    assert parsed["current_job_title"] == "App Developer"
    assert "Bharath Institute" in (parsed["college"] or "")
    assert "Python" in parsed["programming_languages"]
    assert "PyTorch" in parsed["frameworks"]
    assert "Streamlit" in parsed["tools"]
    assert len(parsed["projects"]) == 1
    assert parsed["projects"][0]["name"] == "LLM-Powered Analytics Assistant with RAG"
    assert "FAISS" in parsed["projects"][0]["description"]


def test_full_20_step_upgraded_workflow_duplicates_auto_apply_tracker_and_backup(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Register, upload resume, extract & manually edit profile
    user, _ = register_user(
        db_session,
        email="candidate@example.com",
        password="StrongPassword123",
        full_name="Yashma A",
    )
    resume = create_resume_from_upload(
        db_session,
        user=user,
        filename="yashma.docx",
        content=_make_docx(
            "Yashma A\ncandidate@example.com | +91 9600349653\n"
            "App Developer | Shara Technovate | 2025 - Present\n"
            "Skills: Python, SQL, PyTorch, Machine Learning, FastAPI, RAG, Streamlit\n"
            "Education\nBharath Institute of Higher Education and Research\nB.Tech CSE 2025"
        ),
    )
    profile, _ = parse_resume_to_profile(db_session, user=user, resume_id=resume.id)
    updated_profile = update_user_profile(
        db_session,
        user_id=user.id,
        profile_id=profile.id,
        updates={"location": "Chennai", "spoken_languages": ["English", "Tamil"]},
    )
    assert updated_profile.location == "Chennai"
    assert updated_profile.spoken_languages_json == ["English", "Tamil"]

    # 2. Complete 3-step Job Preferences including extended fields
    pref = save_complete_three_question_setup(
        db_session,
        user=user,
        locations=[{"city_or_region": "Chennai", "work_modes": ["hybrid", "remote"]}],
        roles=[{"role_title": "AI/ML Engineer", "is_ai_suggested": True, "priority_rank": 1}],
        search_duration_days=14,
        experience_level="Fresher / Entry-Level",
        preferred_work_modes=["hybrid", "remote"],
        employment_types=["Full-time", "Internship"],
        salary_expectation="6-10 LPA",
        preferred_skills=["Python", "PyTorch", "RAG"],
    )
    assert pref.setup_completed is True
    assert pref.experience_level == "Fresher / Entry-Level"

    # 3. Search all 6 primary sources in order BEFORE secondary sources
    execution_order: list[str] = []
    now = datetime.now(timezone.utc)

    def _make_fake_connector(key: str, tier: str, rank: int, jobs: list[NormalizedJob]):
        class _Fake:
            portal_key = key
            display_name = key.title()
            support_level = PortalSupportLevel.API_SUPPORTED.value
            source_tier = tier
            source_rank = rank

            def search_jobs(self, _q):
                execution_order.append(key)
                return ConnectorSearchResult(
                    portal_key=key,
                    display_name=key.title(),
                    support_level=self.support_level,
                    source_tier=tier,
                    source_rank=rank,
                    status="ok",
                    jobs=jobs,
                    note="Mocked",
                )

        return _Fake()

    fake_connectors = {
        "naukri": _make_fake_connector("naukri", "primary", 1, []),
        "indeed": _make_fake_connector("indeed", "primary", 2, []),
        "wellfound": _make_fake_connector("wellfound", "primary", 3, []),
        "ziprecruiter": _make_fake_connector("ziprecruiter", "primary", 4, []),
        "linkedin": _make_fake_connector("linkedin", "primary", 5, []),
        "company_career_page": _make_fake_connector(
            "company_career_page",
            "primary",
            6,
            [
                NormalizedJob(
                    portal_key="company_career_page",
                    external_job_id="comp-1",
                    company_name="DeepMinded AI",
                    job_title="AI/ML Engineer",
                    location="Chennai",
                    work_mode="hybrid",
                    employment_type="Full-time",
                    description_text="Python PyTorch Machine Learning RAG FastAPI fresher welcome",
                    job_url="https://deepminded.example/jobs/1",
                    apply_url="https://deepminded.example/jobs/1#apply",
                    source_tier="primary",
                    source_rank=6,
                    posted_at=now - timedelta(days=2),
                ),
                NormalizedJob(
                    portal_key="company_career_page",
                    external_job_id="comp-2",
                    company_name="DeepMinded AI",
                    job_title="Data Analyst",  # genuinely different role at same company
                    location="Chennai",
                    work_mode="remote",
                    employment_type="Full-time",
                    description_text="SQL Python Power BI analytics",
                    job_url="https://deepminded.example/jobs/2",
                    apply_url="https://deepminded.example/jobs/2#apply",
                    source_tier="primary",
                    source_rank=6,
                    posted_at=now - timedelta(days=1),
                ),
            ],
        ),
        "foundit": _make_fake_connector(
            "foundit",
            "secondary",
            10,
            [
                # Cross-portal duplicate of DeepMinded AI — AI/ML Engineer
                NormalizedJob(
                    portal_key="foundit",
                    external_job_id="fnd-99",
                    company_name="DeepMinded AI",
                    job_title="AI/ML Engineer",
                    location="Chennai",
                    work_mode="hybrid",
                    description_text="Python PyTorch RAG",
                    job_url="https://foundit.example/jobs/99",
                    apply_url="https://foundit.example/jobs/99#apply",
                    source_tier="secondary",
                    source_rank=10,
                    posted_at=now - timedelta(days=2),
                )
            ],
        ),
    }
    monkeypatch.setattr("app.services.search_service.get_all_connectors", lambda: fake_connectors)

    run1 = execute_job_search(db_session, user=user)
    # Primary 6 ran first in exact order, THEN Secondary
    assert execution_order == [
        "naukri",
        "indeed",
        "wellfound",
        "ziprecruiter",
        "linkedin",
        "company_career_page",
        "foundit",
    ]
    assert run1.total_discovered == 2
    assert run1.total_duplicates_skipped == 1

    unified = list_unified_jobs_for_user(db_session, user_id=user.id)
    assert len(unified) == 2
    aiml_job = next(r["job"] for r in unified if r["job"].job_title == "AI/ML Engineer")
    analyst_job = next(r["job"] for r in unified if r["job"].job_title == "Data Analyst")

    # Save job bookmark
    assert toggle_saved_job(db_session, user_id=user.id, job_id=aiml_job.id, save=True) is True
    assert len(db_session.scalars(select(SavedJob).where(SavedJob.user_id == user.id)).all()) == 1

    # Select AI/ML Engineer for Auto Apply
    assert set_jobs_selection(db_session, user_id=user.id, job_ids=[aiml_job.id], selected=True) == 1
    queue = get_auto_apply_queue_summary(db_session, user_id=user.id)
    assert queue["selected_jobs"] == 1

    # Require explicit authorization
    with pytest.raises(ValueError, match="Explicit user authorization"):
        start_sequential_auto_apply_batch(
            db_session, user=user, job_ids=[aiml_job.id], authorized_by_user=False, background=False
        )

    # Start sequential batch -> pauses on Missing Info (notice_period, expected_ctc, work_authorization)
    batch = start_sequential_auto_apply_batch(
        db_session, user=user, job_ids=[aiml_job.id], authorized_by_user=True, background=False
    )
    assert batch.status == AutoApplyBatchStatus.COMPLETED.value
    assert batch.requires_input_count == 1

    pending = list_missing_info_requests(db_session, user_id=user.id)
    assert len(pending) == 3
    for req, _app in pending:
        answer_missing_info_request(
            db_session,
            user=user,
            request_id=req.id,
            answer_text="30 days" if req.field_key == "notice_period" else "8 LPA",
            save_to_profile=True,
        )
    assert len(db_session.scalars(select(ApplicationAnswer).where(ApplicationAnswer.user_id == user.id)).all()) == 3

    # Test submission failure -> retry failed -> verified success
    monkeypatch.setattr(
        "app.services.application_service.submit_verified_application",
        lambda **_kw: SubmissionResult(submitted=False, error_message="Temporary 503"),
    )
    set_jobs_selection(db_session, user_id=user.id, job_ids=[aiml_job.id], selected=True)
    batch_fail = start_sequential_auto_apply_batch(
        db_session, user=user, job_ids=[aiml_job.id], authorized_by_user=True, background=False
    )
    assert batch_fail.failed_count == 1

    monkeypatch.setattr(
        "app.services.application_service.submit_verified_application",
        lambda **_kw: SubmissionResult(
            submitted=True, confirmation_reference="DM-2026-001", logs=["Confirmed"]
        ),
    )
    batch_retry = retry_failed_applications(db_session, user=user, background=False)
    assert batch_retry.completed_count == 1

    # Verify Application Tracker + cross-portal duplicate blocking on new search
    tracker_rows = list_application_history(db_session, user_id=user.id, only_already_applied=True)
    assert len(tracker_rows) == 1
    applied_app = tracker_rows[0][0]
    assert applied_app.confirmation_reference == "DM-2026-001"

    # Cross-portal duplicate with different external URL on Indeed -> marked already_applied & unselectable!
    fake_connectors["indeed"] = _make_fake_connector(
        "indeed",
        "primary",
        2,
        [
            NormalizedJob(
                portal_key="indeed",
                external_job_id="ind-777",
                company_name="DeepMinded AI",
                job_title="AI/ML Engineer",
                location="Chennai (Remote)",
                work_mode="remote",
                description_text="Same role mirrored on Indeed",
                job_url="https://in.indeed.com/viewjob?jk=777",
                apply_url="https://in.indeed.com/viewjob?jk=777",
                source_tier="primary",
                source_rank=2,
                posted_at=now - timedelta(days=1),
            )
        ],
    )
    execute_job_search(db_session, user=user)
    unified_after = list_unified_jobs_for_user(db_session, user_id=user.id)
    indeed_mirror = next(r for r in unified_after if r["job"].portal_key == "indeed")
    assert indeed_mirror["job"].duplicate_status == "already_applied"
    assert indeed_mirror["application_status"] == "Already Applied"
    assert set_jobs_selection(db_session, user_id=user.id, job_ids=[indeed_mirror["job"].id], selected=True) == 0

    # Genuinely different role at same company is NOT blocked
    assert analyst_job.duplicate_status != "already_applied"

    # Manual status update + notes + Pause/Stop batch control
    updated_tracker = update_application_status(
        db_session,
        user=user,
        application_id=applied_app.id,
        new_status=ApplicationStatus.INTERVIEW,
        notes="HR screening booked for Friday",
    )
    assert updated_tracker.notes == "HR screening booked for Friday"

    # Pause & Stop control check (create batch row cleanly without touching prod DB thread)
    set_jobs_selection(db_session, user_id=user.id, job_ids=[analyst_job.id], selected=True)
    b_ctrl = start_sequential_auto_apply_batch(
        db_session, user=user, job_ids=[analyst_job.id], authorized_by_user=True, background=False
    )
    paused = control_auto_apply_batch(db_session, user=user, batch_id=b_ctrl.id, action="pause")
    assert paused.status == AutoApplyBatchStatus.PAUSED.value
    resumed = control_auto_apply_batch(
        db_session, user=user, batch_id=b_ctrl.id, action="resume", background=False
    )
    assert resumed.status == AutoApplyBatchStatus.COMPLETED.value
    stopped = control_auto_apply_batch(db_session, user=user, batch_id=b_ctrl.id, action="stop")
    assert stopped.status == AutoApplyBatchStatus.STOPPED.value

    # Logout / re-login & JSON Backup Export / Restore
    authed, _ = authenticate_user(db_session, email="candidate@example.com", password="StrongPassword123")
    assert authed.id == user.id
    overview = get_dashboard_overview(db_session, user_id=user.id)
    assert overview["interviews"] == 1
    assert overview["already_applied_jobs"] >= 1

    bundle = export_user_backup_bundle(db_session, user=user)
    assert bundle["schema_version"] == "2.0"
    restored = restore_user_backup_bundle(db_session, user=user, bundle=bundle)
    assert isinstance(restored, dict)

    assert len(db_session.scalars(select(AutoApplyLog).where(AutoApplyLog.user_id == user.id)).all()) >= 2
    assert len(db_session.scalars(select(ActivityLog).where(ActivityLog.user_id == user.id)).all()) >= 2

    # All 8-section UI templates compile cleanly
    for tpl in (
        "base.html",
        "dashboard.html",
        "resumes.html",
        "profile.html",
        "preferences.html",
        "search.html",
        "auto_apply.html",
        "tracker.html",
        "settings.html",
        "login.html",
        "register.html",
    ):
        templates.get_template(tpl)
