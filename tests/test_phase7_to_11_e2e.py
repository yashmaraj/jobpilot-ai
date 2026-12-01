"""Phases 7-11 verification tests: autofill, missing info assistant, workflow, dashboard, security."""

import io
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from docx import Document
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.automation.autofill_engine import SubmissionResult, build_autofill_plan
from app.automation.form_inspector import default_ats_form_fields, inspect_application_html
from app.connectors.base import ConnectorSearchResult, NormalizedJob
from app.core.config import get_settings
from app.core.enums import ApplicationStatus, PortalSupportLevel
from app.models import Application, AuditLog
from app.services.application_service import (
    approve_and_submit_application,
    run_full_ai_workflow,
    update_application_status,
)
from app.services.auth_service import register_user
from app.services.dashboard_service import get_dashboard_overview, list_application_history
from app.services.missing_info_service import (
    answer_missing_info_request,
    list_missing_info_requests,
    list_saved_answers,
)
from app.services.preference_service import save_complete_three_question_setup
from app.services.profile_service import parse_resume_to_profile, update_automation_settings
from app.services.resume_service import create_resume_from_upload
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


def test_html_form_inspector_and_captcha_detection(tmp_path: Path) -> None:
    clean_html = """
    <form action="/apply" method="post">
      <label for="fn">Full Name</label><input id="fn" name="full_name" required />
      <label for="em">Email</label><input id="em" name="email" type="email" required />
      <label for="ctc">Expected CTC</label><input id="ctc" name="expected_ctc" required />
      <input type="file" name="resume" required />
    </form>
    """
    res = inspect_application_html(clean_html)
    assert res.is_automated_submission_permitted is True
    assert res.blocked_reason is None
    assert len(res.fields) == 4

    resume_file = tmp_path / "cv.pdf"
    resume_file.write_bytes(b"%PDF-1.4 sample")

    plan = build_autofill_plan(
        fields=res.fields,
        profile_data={"full_name": "Kiran Rao", "email": "kiran@example.com"},
        saved_answers={},
        resume_file_path=str(resume_file),
        company_name="Acme",
        job_title="ML Engineer",
    )
    assert plan.is_ready_to_submit is False
    assert [q.field_key for q in plan.missing_questions] == ["expected_ctc"]

    captcha_html = '<form><div class="g-recaptcha"></div><input name="email" /></form>'
    blocked_res = inspect_application_html(captcha_html)
    assert blocked_res.is_automated_submission_permitted is False
    assert "g-recaptcha" in (blocked_res.blocked_reason or "")


def test_end_to_end_workflow_missing_info_approval_submission_and_dashboard(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    u1, _ = register_user(db_session, email="e2e1@example.com", password="StrongPassword123", full_name="Priya Nair")
    u2, _ = register_user(db_session, email="e2e2@example.com", password="StrongPassword123", full_name="Other User")

    resume = create_resume_from_upload(
        db_session,
        user=u1,
        filename="priya_ai.docx",
        content=_make_docx(
            "Priya Nair\npriya.nair@example.com | +91 9876543210 | Chennai\n"
            "2+ years experience\nSkills: Python, FastAPI, PyTorch, Machine Learning, LLM, RAG, SQL, Docker\n"
            "Education: B.Tech Computer Science, 2022"
        ),
    )
    parse_resume_to_profile(db_session, user=u1, resume_id=resume.id)
    save_complete_three_question_setup(
        db_session,
        user=u1,
        locations=[{"city_or_region": "Chennai", "work_modes": ["hybrid", "remote"]}],
        roles=[{"role_title": "AI/ML Engineer", "is_ai_suggested": True, "priority_rank": 1}],
        search_duration_days=7,
    )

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
                        external_job_id="gh-101",
                        company_name="VectorLabs",
                        job_title="AI/ML Engineer",
                        location="Chennai",
                        work_mode="hybrid",
                        description_text="Python FastAPI PyTorch Machine Learning LLM RAG Docker 1+ years experience",
                        job_url="https://boards.greenhouse.io/vectorlabs/jobs/101",
                        apply_url="https://boards.greenhouse.io/vectorlabs/jobs/101#app",
                        posted_at=now - timedelta(days=1),
                    ),
                ],
                note="Mocked Greenhouse",
            )

    monkeypatch.setattr(
        "app.services.search_service.get_all_connectors",
        lambda: {"greenhouse": FakeGreenhouse()},
    )

    # Phase 9: Step 1 -> Run 1-button workflow; pauses on Missing Information (notice_period, expected_ctc, work_authorization)
    summary = run_full_ai_workflow(db_session, user=u1)
    assert summary["discovered"] == 1
    assert summary["matched"] == 1
    assert summary["missing_information"] == 1
    assert summary["submitted"] == 0

    pending = list_missing_info_requests(db_session, user_id=u1.id)
    assert len(pending) == 3
    # Isolation check: u2 sees nothing
    assert list_missing_info_requests(db_session, user_id=u2.id) == []

    # Phase 8: Answer all missing questions with consent to save encrypted
    sample_answers = {
        "notice_period": "30 days",
        "expected_ctc": "18 LPA",
        "work_authorization": "Authorized to work in India",
    }
    last_app = None
    for req, _app in pending:
        _updated_req, last_app = answer_missing_info_request(
            db_session,
            user=u1,
            request_id=req.id,
            answer_text=sample_answers[req.field_key],
            save_to_profile=True,
        )
    assert last_app is not None
    assert last_app.status == ApplicationStatus.AWAITING_USER_APPROVAL.value
    assert len(list_saved_answers(db_session, user_id=u1.id)) == 3

    # Phase 9: Mock verified submission failure first -> never falsely mark Submitted!
    monkeypatch.setattr(
        "app.services.application_service.submit_verified_application",
        lambda **_kw: SubmissionResult(submitted=False, error_message="HTTP 500 from ATS"),
    )
    failed_app = approve_and_submit_application(db_session, user=u1, application_id=last_app.id)
    assert failed_app.status == ApplicationStatus.SUBMISSION_FAILED.value
    assert failed_app.applied_at is None

    # Mock verified submission success -> marks Submitted with confirmation reference + AuditLog
    monkeypatch.setattr(
        "app.services.application_service.submit_verified_application",
        lambda **_kw: SubmissionResult(
            submitted=True,
            confirmation_reference="gh-conf-9988",
            logs=["Verified confirmation page"],
        ),
    )
    submitted_app = approve_and_submit_application(db_session, user=u1, application_id=last_app.id)
    assert submitted_app.status == ApplicationStatus.SUBMITTED.value
    assert submitted_app.confirmation_reference == "gh-conf-9988"
    assert submitted_app.applied_at is not None

    # Post-apply status tracking (Interview)
    interview_app = update_application_status(
        db_session,
        user=u1,
        application_id=submitted_app.id,
        new_status=ApplicationStatus.INTERVIEW,
        notes="Technical round scheduled",
    )
    assert interview_app.status == ApplicationStatus.INTERVIEW.value

    # Re-run workflow with auto-submit ON: saved answers mean 0 new MissingInfoRequests, and duplicate app is skipped!
    update_automation_settings(
        db_session,
        user=u1,
        auto_submit_enabled=True,
        require_approval_before_submit=False,
    )
    summary_2 = run_full_ai_workflow(db_session, user=u1)
    assert summary_2["duplicates_skipped"] == 1
    assert summary_2["missing_information"] == 0

    # Phase 10: Dashboard overview & filtering + isolation
    overview = get_dashboard_overview(db_session, user_id=u1.id)
    assert overview["total_jobs_discovered"] == 1
    assert overview["duplicate_jobs_skipped"] == 1
    assert overview["jobs_by_portal"]["greenhouse"] == 1

    filtered = list_application_history(
        db_session, user_id=u1.id, company="VectorLabs", status=ApplicationStatus.INTERVIEW.value
    )
    assert len(filtered) == 1
    assert list_application_history(db_session, user_id=u2.id) == []

    # Audit log verification
    audit_actions = {
        row.action
        for row in db_session.scalars(select(AuditLog).where(AuditLog.user_id == u1.id)).all()
    }
    assert {"missing_info_answered", "application_submission_failed", "application_submitted", "application_status_updated"}.issubset(audit_actions)

    # All Jinja2 templates compile cleanly
    for tpl in (
        "base.html",
        "login.html",
        "register.html",
        "resumes.html",
        "profile.html",
        "preferences.html",
        "search.html",
        "matches.html",
        "missing_info.html",
        "dashboard.html",
        "settings.html",
    ):
        templates.get_template(tpl)
