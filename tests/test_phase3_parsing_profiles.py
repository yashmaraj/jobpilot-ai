"""Phase 3 verification tests: resume parsing, grounded AI merge, profiles, and LLM settings."""

import io
from pathlib import Path

import pytest
from docx import Document
from sqlalchemy.orm import Session

from app.ai.llm_client import LLMConfig, resolve_llm_config
from app.ai.resume_parser import parse_resume_deterministic, parse_resume_with_ai
from app.core.config import get_settings
from app.services.auth_service import register_user
from app.services.profile_service import (
    get_user_profile_or_raise,
    list_user_profiles,
    parse_resume_to_profile,
    update_automation_settings,
    update_user_profile,
)
from app.services.resume_service import create_resume_from_upload
from app.web.routes import templates


SAMPLE_RESUME_TEXT = """
Ananya Krishnan
ananya.krishnan@example.com | +91 9876543210 | Chennai, India
https://linkedin.com/in/ananyak | https://github.com/ananyak

SUMMARY
Machine Learning Engineer with 3+ years of experience building NLP pipelines, RAG systems, and FastAPI microservices.

TECHNICAL SKILLS
Python, FastAPI, PyTorch, Scikit-learn, NLP, LLM, RAG, LangChain, PostgreSQL, Docker, AWS, Git

EXPERIENCE
Machine Learning Engineer | NeuralWorks AI | 2023 - Present
- Built production RAG pipelines using Python, LangChain, and FastAPI.
- Fine-tuned transformer models in PyTorch for document classification.

Junior Python Developer | DataPulse Tech | 2021 - 2023
- Developed REST API services with FastAPI and PostgreSQL.

PROJECTS
Resume Matcher Engine: Built semantic resume-to-job ranking using Scikit-learn and Python.

EDUCATION
B.Tech in Computer Science and Engineering, Anna University, 2021

CERTIFICATIONS
AWS Certified Machine Learning - Specialty
"""


def _make_docx_from_text(text: str) -> bytes:
    doc = Document()
    for line in text.strip().splitlines():
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_dir", tmp_path / "storage")
    settings.ensure_directories()


def test_deterministic_resume_parser_extracts_all_sections() -> None:
    parsed = parse_resume_deterministic(SAMPLE_RESUME_TEXT)
    assert parsed["full_name"] == "Ananya Krishnan"
    assert parsed["email"] == "ananya.krishnan@example.com"
    assert "+91 9876543210" in (parsed["phone"] or "")
    assert parsed["location"] == "Chennai"
    assert parsed["links"]["linkedin"] == "https://linkedin.com/in/ananyak"
    assert parsed["links"]["github"] == "https://github.com/ananyak"
    assert parsed["total_experience_years"] == 3.0
    assert "Python" in parsed["skills"]
    assert "PyTorch" in parsed["skills"]
    assert "FastAPI" in parsed["skills"]
    assert len(parsed["experience"]) >= 2
    assert len(parsed["education"]) >= 1
    assert len(parsed["projects"]) >= 1
    assert "AWS Certified Machine Learning - Specialty" in parsed["certifications"]
    assert "AI/ML Engineer" in parsed["suggested_roles"]


def test_ai_parser_prevents_hallucinated_skills(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_llm_call(**_kwargs):
        return {
            "full_name": "Ananya Krishnan",
            "skills": ["Python", "Kubernetes", "Rust"],  # Kubernetes & Rust NOT in resume!
            "suggested_roles": ["AI/ML Engineer", "LLM Engineer"],
        }

    monkeypatch.setattr("app.ai.resume_parser.generate_json_with_llm", fake_llm_call)
    merged, mode = parse_resume_with_ai(
        SAMPLE_RESUME_TEXT,
        LLMConfig(provider="gemini", gemini_api_key="fake-key"),
    )
    assert mode == "llm:gemini"
    assert "Python" in merged["skills"]
    assert "Kubernetes" not in merged["skills"]
    assert "Rust" not in merged["skills"]
    assert "LLM Engineer" in merged["suggested_roles"]


def test_profile_persistence_editing_isolation_and_encrypted_gemini_key(db_session: Session) -> None:
    u1, _ = register_user(db_session, email="p1@example.com", password="StrongPassword123", full_name="P1")
    u2, _ = register_user(db_session, email="p2@example.com", password="StrongPassword123", full_name="P2")

    settings_row = update_automation_settings(
        db_session,
        user=u1,
        llm_provider="rule_only",
        gemini_api_key="secret-gemini-pro-key-xyz",
        gemini_model="gemini-2.5-pro",
    )
    assert settings_row.gemini_api_key_encrypted is not None
    assert "secret-gemini-pro-key-xyz" not in settings_row.gemini_api_key_encrypted
    resolved = resolve_llm_config(settings_row)
    assert resolved.gemini_api_key == "secret-gemini-pro-key-xyz"

    resume = create_resume_from_upload(
        db_session,
        user=u1,
        filename="ananya.docx",
        content=_make_docx_from_text(SAMPLE_RESUME_TEXT),
    )
    profile, mode = parse_resume_to_profile(db_session, user=u1, resume_id=resume.id)
    assert mode == "rule_based"
    assert profile.email == "ananya.krishnan@example.com"
    assert len(list_user_profiles(db_session, user_id=u1.id)) == 1
    assert list_user_profiles(db_session, user_id=u2.id) == []

    # Isolation: u2 cannot access or edit u1's profile
    with pytest.raises(LookupError):
        get_user_profile_or_raise(db_session, user_id=u2.id, profile_id=profile.id)

    updated = update_user_profile(
        db_session,
        user_id=u1.id,
        profile_id=profile.id,
        updates={"location": "Bangalore", "skills": ["SQL", "Pandas", "Power BI", "Excel"]},
    )
    assert updated.location == "Bangalore"
    assert "Data Analyst" in updated.suggested_roles_json

    # Verify new Phase 3 Jinja2 templates compile cleanly
    for tpl in ("profile.html", "settings.html"):
        templates.get_template(tpl)
