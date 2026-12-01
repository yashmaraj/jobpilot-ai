"""Phase 6 verification tests: 0-100 job matching, categories, eligibility, and ranking."""

import io
from pathlib import Path

import pytest
from docx import Document
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.job_matcher import cosine_tfidf_similarity, evaluate_job_match
from app.core.config import get_settings
from app.core.enums import ApplicationStatus, MatchCategory
from app.models import Application, DiscoveredJob
from app.services.auth_service import register_user
from app.services.matching_service import list_user_matches, run_job_matching_for_user
from app.services.preference_service import save_complete_three_question_setup
from app.services.profile_service import parse_resume_to_profile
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


def test_tfidf_similarity_and_match_evaluation() -> None:
    sim_high = cosine_tfidf_similarity(
        "Python FastAPI PyTorch Machine Learning LLM RAG",
        "Seeking AI/ML Engineer skilled in Python, FastAPI, PyTorch, LLM, RAG",
    )
    sim_low = cosine_tfidf_similarity(
        "Python FastAPI PyTorch Machine Learning",
        "Truck fleet logistics dispatcher warehouse coordinator",
    )
    assert sim_high > sim_low

    excellent = evaluate_job_match(
        resume_raw_text="Python FastAPI PyTorch Machine Learning NLP LLM RAG Docker B.Tech Computer Science 3 years experience",
        candidate_skills=["Python", "FastAPI", "PyTorch", "Machine Learning", "NLP", "LLM", "RAG", "Docker"],
        candidate_experience_years=3.0,
        candidate_education=[{"degree": "B.Tech Computer Science", "year": "2022"}],
        preferred_roles=["AI/ML Engineer"],
        preferred_locations=[{"city_or_region": "Chennai", "work_modes": ["hybrid", "onsite"]}],
        job_title="AI/ML Engineer",
        job_location="Chennai, India",
        job_work_mode="hybrid",
        job_description="Build production LLM and RAG pipelines using Python, PyTorch, FastAPI, Docker. 2+ years experience. Bachelor's degree.",
    )
    assert excellent.eligibility_passed is True
    assert excellent.match_score >= 80.0
    assert excellent.match_category == MatchCategory.EXCELLENT.value
    assert excellent.missing_skills == []

    # Eligibility failure: senior role requiring 8+ yrs vs 1 yr candidate, wrong location/mode
    ineligible = evaluate_job_match(
        resume_raw_text="Python SQL",
        candidate_skills=["Python", "SQL"],
        candidate_experience_years=1.0,
        candidate_education=[],
        preferred_roles=["Data Analyst"],
        preferred_locations=[{"city_or_region": "Bangalore", "work_modes": ["remote"]}],
        job_title="Principal Staff ML Architect",
        job_location="Bangalore, India",
        job_work_mode="onsite",  # user requested remote ONLY for Bangalore
        job_description="Requires 8+ years experience and Ph.D. required in Distributed Systems, Kubernetes, Go.",
    )
    assert ineligible.eligibility_passed is False
    assert ineligible.match_category == MatchCategory.NOT_SUITABLE.value


def test_matching_service_persists_scores_and_queues_only_eligible_applications(
    db_session: Session,
) -> None:
    user, _ = register_user(db_session, email="m@example.com", password="StrongPassword123", full_name="Match User")
    resume = create_resume_from_upload(
        db_session,
        user=user,
        filename="cv.docx",
        content=_make_docx(
            "Match User\nChennai\n2+ years experience\nSkills: Python, FastAPI, PyTorch, Machine Learning, SQL, Docker\nB.Tech CSE"
        ),
    )
    parse_resume_to_profile(db_session, user=user, resume_id=resume.id)
    save_complete_three_question_setup(
        db_session,
        user=user,
        locations=[{"city_or_region": "Chennai", "work_modes": ["hybrid", "remote"]}],
        roles=[{"role_title": "AI/ML Engineer", "is_ai_suggested": True, "priority_rank": 1}],
        search_duration_days=7,
    )

    good_job = DiscoveredJob(
        user_id=user.id,
        portal_key="greenhouse",
        dedupe_hash="hash-good-1",
        company_name="GoodAI",
        job_title="AI/ML Engineer",
        location="Chennai",
        work_mode="hybrid",
        description_text="Python FastAPI PyTorch Machine Learning SQL Docker 1+ years experience",
        job_url="https://good.example/1",
        apply_url="https://good.example/1#app",
    )
    bad_job = DiscoveredJob(
        user_id=user.id,
        portal_key="lever",
        dedupe_hash="hash-bad-2",
        company_name="MismatchCorp",
        job_title="Senior Director of Finance",
        location="New York",
        work_mode="onsite",
        description_text="Requires 10+ years corporate accounting and CPA",
        job_url="https://bad.example/2",
        apply_url="https://bad.example/2#app",
    )
    db_session.add_all([good_job, bad_job])
    db_session.commit()

    matches = run_job_matching_for_user(db_session, user=user)
    assert len(matches) == 2
    assert matches[0].job_id == good_job.id
    assert matches[0].eligibility_passed is True
    assert matches[1].match_category == MatchCategory.NOT_SUITABLE.value

    # Only eligible matched job enters Application pipeline
    apps = list(db_session.scalars(select(Application).where(Application.user_id == user.id)).all())
    assert len(apps) == 1
    assert apps[0].company_name == "GoodAI"
    assert apps[0].status == ApplicationStatus.MATCHED.value

    assert len(list_user_matches(db_session, user_id=user.id)) == 2
    templates.get_template("matches.html")
