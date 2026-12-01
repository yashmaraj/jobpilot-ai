"""Phase 4 verification tests: exact 3-question setup, multi-city modes, roles, and 7/14-day window."""

import io
from pathlib import Path

import pytest
from docx import Document
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.schemas.preference import DurationPreferenceUpdate, ThreeQuestionSetupRequest
from app.services.auth_service import register_user
from app.services.preference_service import (
    add_user_location,
    delete_user_location,
    get_ai_role_suggestions_for_user,
    get_or_create_job_preference,
    list_user_locations,
    list_user_roles,
    save_complete_three_question_setup,
    set_search_duration,
    update_user_location,
    upsert_user_roles,
)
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


def test_question_1_multi_city_different_work_modes_crud(db_session: Session) -> None:
    user, _ = register_user(db_session, email="q1@example.com", password="StrongPassword123", full_name="Q1")

    chennai = add_user_location(
        db_session, user_id=user.id, city_or_region="Chennai", country="India", work_modes=["hybrid", "onsite"]
    )
    bangalore = add_user_location(
        db_session, user_id=user.id, city_or_region="Bangalore", country="India", work_modes=["remote"]
    )
    anywhere = add_user_location(
        db_session, user_id=user.id, city_or_region="Anywhere in India", work_modes=["remote"]
    )
    assert len(list_user_locations(db_session, user_id=user.id)) == 3
    assert set(chennai.work_modes_json) == {"hybrid", "onsite"}
    assert bangalore.work_modes_json == ["remote"]

    edited = update_user_location(
        db_session, user_id=user.id, location_id=bangalore.id, work_modes=["remote", "hybrid"]
    )
    assert set(edited.work_modes_json) == {"remote", "hybrid"}

    delete_user_location(db_session, user_id=user.id, location_id=anywhere.id)
    assert len(list_user_locations(db_session, user_id=user.id)) == 2


def test_question_2_ai_suggested_and_custom_prioritized_roles(db_session: Session) -> None:
    user, _ = register_user(db_session, email="q2@example.com", password="StrongPassword123", full_name="Q2")
    resume = create_resume_from_upload(
        db_session,
        user=user,
        filename="ml.docx",
        content=_make_docx("Python, PyTorch, Machine Learning, NLP, FastAPI, LLM, RAG"),
    )
    parse_resume_to_profile(db_session, user=user, resume_id=resume.id)

    suggestions = get_ai_role_suggestions_for_user(db_session, user_id=user.id)
    assert "AI/ML Engineer" in suggestions
    assert "Applied AI Engineer" in suggestions  # equivalent title discovered

    saved = upsert_user_roles(
        db_session,
        user_id=user.id,
        roles=[
            {"role_title": "AI/ML Engineer", "is_ai_suggested": True, "priority_rank": 1},
            {"role_title": "Custom LLM Architect", "is_ai_suggested": False, "priority_rank": 2},
        ],
    )
    assert [r.role_title for r in saved] == ["AI/ML Engineer", "Custom LLM Architect"]
    assert saved[0].is_ai_suggested is True
    assert saved[1].is_ai_suggested is False


def test_question_3_duration_strictly_7_or_14_and_complete_setup(db_session: Session) -> None:
    with pytest.raises(ValidationError):
        DurationPreferenceUpdate(search_duration_days=30)  # type: ignore[arg-type]

    user, _ = register_user(db_session, email="q3@example.com", password="StrongPassword123", full_name="Q3")
    with pytest.raises(ValueError, match="7 or 14"):
        save_complete_three_question_setup(
            db_session,
            user=user,
            locations=[{"city_or_region": "Chennai", "work_modes": ["hybrid"]}],
            roles=[{"role_title": "Python Developer"}],
            search_duration_days=21,
        )

    req = ThreeQuestionSetupRequest(
        locations=[
            {"city_or_region": "Chennai", "work_modes": ["hybrid", "onsite"]},
            {"city_or_region": "Anywhere in India", "work_modes": ["remote"]},
        ],
        roles=[
            {"role_title": "AI/ML Engineer", "is_ai_suggested": True, "priority_rank": 1},
            {"role_title": "Python Developer", "is_ai_suggested": False, "priority_rank": 2},
        ],
        search_duration_days=14,
    )
    pref = save_complete_three_question_setup(
        db_session,
        user=user,
        locations=[l.model_dump() for l in req.locations],
        roles=[r.model_dump() for r in req.roles],
        search_duration_days=req.search_duration_days,
    )
    assert pref.setup_completed is True
    assert pref.search_duration_days == 14
    assert len(list_user_locations(db_session, user_id=user.id)) == 2
    assert len(list_user_roles(db_session, user_id=user.id)) == 2

    # Changing duration to 7 keeps setup complete
    updated = set_search_duration(db_session, user_id=user.id, search_duration_days=7)
    assert updated.search_duration_days == 7
    assert get_or_create_job_preference(db_session, user_id=user.id).setup_completed is True

    # Verify template compiles
    templates.get_template("preferences.html")
