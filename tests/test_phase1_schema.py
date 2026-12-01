"""Phase 1 verification tests: schema, constraints, isolation, security, and health API."""

import pytest
from fastapi import FastAPI
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.health import health_check, list_portal_capabilities
from app.core.enums import ApplicationStatus, PortalSupportLevel
from app.core.security import (
    create_access_token,
    decode_access_token,
    decrypt_sensitive_value,
    encrypt_sensitive_value,
    hash_password,
    verify_password,
)
from app.models import (
    Application,
    CandidateAnswer,
    DiscoveredJob,
    JobPreference,
    PortalConfig,
    Resume,
    User,
)


def test_all_expected_tables_exist(db_session: Session) -> None:
    inspector = inspect(db_session.bind)
    tables = set(inspector.get_table_names())
    expected = {
        "users",
        "automation_settings",
        "audit_logs",
        "resumes",
        "candidate_profiles",
        "candidate_answers",
        "job_preferences",
        "preferred_locations",
        "preferred_roles",
        "portal_configs",
        "user_portal_credentials",
        "company_career_sources",
        "search_runs",
        "discovered_jobs",
        "job_matches",
        "applications",
        "missing_info_requests",
    }
    assert expected.issubset(tables)


def test_password_hashing_and_jwt_roundtrip() -> None:
    hashed = hash_password("StrongPass!2026")
    assert hashed.startswith("pbkdf2_sha256$")
    assert verify_password("StrongPass!2026", hashed) is True
    assert verify_password("WrongPass!2026", hashed) is False

    token = create_access_token("user-123", {"email": "alice@example.com"})
    claims = decode_access_token(token)
    assert claims["sub"] == "user-123"
    assert claims["email"] == "alice@example.com"


def test_sensitive_answer_encryption_roundtrip() -> None:
    secret_ctc = "14.5 LPA"
    ciphertext = encrypt_sensitive_value(secret_ctc)
    assert ciphertext != secret_ctc
    assert decrypt_sensitive_value(ciphertext) == secret_ctc


def test_job_preference_duration_enforces_7_or_14_days(db_session: Session) -> None:
    user = User(email="pref@example.com", password_hash=hash_password("Pass12345!"), full_name="Pref User")
    db_session.add(user)
    db_session.commit()

    valid_pref = JobPreference(user_id=user.id, search_duration_days=14)
    db_session.add(valid_pref)
    db_session.commit()

    valid_pref.search_duration_days = 30
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_duplicate_application_prevented_per_user_and_allowed_across_users(db_session: Session) -> None:
    user1 = User(email="u1@example.com", password_hash=hash_password("Pass12345!"), full_name="User One")
    user2 = User(email="u2@example.com", password_hash=hash_password("Pass12345!"), full_name="User Two")
    db_session.add_all([user1, user2])
    db_session.commit()

    dedupe_hash = "abc123dedupehash"
    job1 = DiscoveredJob(
        user_id=user1.id,
        portal_key="greenhouse",
        dedupe_hash=dedupe_hash,
        company_name="Acme AI",
        job_title="ML Engineer",
        location="Chennai",
        work_mode="hybrid",
        description_text="Build ML pipelines",
        job_url="https://boards.greenhouse.io/acme/jobs/1",
        apply_url="https://boards.greenhouse.io/acme/jobs/1#app",
    )
    job2 = DiscoveredJob(
        user_id=user2.id,
        portal_key="greenhouse",
        dedupe_hash=dedupe_hash,
        company_name="Acme AI",
        job_title="ML Engineer",
        location="Chennai",
        work_mode="hybrid",
        description_text="Build ML pipelines",
        job_url="https://boards.greenhouse.io/acme/jobs/1",
        apply_url="https://boards.greenhouse.io/acme/jobs/1#app",
    )
    db_session.add_all([job1, job2])
    db_session.commit()

    app1 = Application(
        user_id=user1.id,
        job_id=job1.id,
        job_dedupe_hash=dedupe_hash,
        company_name="Acme AI",
        job_title="ML Engineer",
        location="Chennai",
        work_mode="hybrid",
        portal_key="greenhouse",
        job_url=job1.job_url,
        apply_url=job1.apply_url,
        status=ApplicationStatus.DISCOVERED.value,
    )
    app2_other_user = Application(
        user_id=user2.id,
        job_id=job2.id,
        job_dedupe_hash=dedupe_hash,
        company_name="Acme AI",
        job_title="ML Engineer",
        location="Chennai",
        work_mode="hybrid",
        portal_key="greenhouse",
        job_url=job2.job_url,
        apply_url=job2.apply_url,
        status=ApplicationStatus.DISCOVERED.value,
    )
    db_session.add_all([app1, app2_other_user])
    db_session.commit()

    duplicate_same_user = Application(
        user_id=user1.id,
        job_id=job1.id,
        job_dedupe_hash=dedupe_hash,
        company_name="Acme AI",
        job_title="ML Engineer",
        location="Chennai",
        work_mode="hybrid",
        portal_key="greenhouse",
        job_url=job1.job_url,
        apply_url=job1.apply_url,
        status=ApplicationStatus.MATCHED.value,
    )
    db_session.add(duplicate_same_user)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_user_deletion_cascades_all_user_data(db_session: Session) -> None:
    user = User(email="delete@example.com", password_hash=hash_password("Pass12345!"), full_name="Del User")
    db_session.add(user)
    db_session.commit()

    resume = Resume(
        user_id=user.id,
        title="ML Resume",
        original_filename="cv.pdf",
        file_path="storage/resumes/u/cv.pdf",
        file_type="pdf",
        file_hash="deadbeef",
        file_size_bytes=1024,
    )
    answer = CandidateAnswer(
        user_id=user.id,
        question_key="notice_period_days",
        question_text="What is your notice period?",
        answer_encrypted=encrypt_sensitive_value("30 days"),
    )
    db_session.add_all([resume, answer])
    db_session.commit()

    db_session.delete(user)
    db_session.commit()

    assert db_session.scalars(select(Resume).where(Resume.user_id == user.id)).all() == []
    assert db_session.scalars(select(CandidateAnswer).where(CandidateAnswer.user_id == user.id)).all() == []


def test_health_and_portal_capabilities_endpoints(fastapi_app: FastAPI, db_session: Session) -> None:
    openapi_paths = set(fastapi_app.openapi()["paths"].keys())
    assert "/api/v1/health" in openapi_paths
    assert "/api/v1/portals/capabilities" in openapi_paths

    health = health_check(db=db_session)
    assert health.status == "ok"
    assert health.database_connected is True
    assert health.portals_registered >= 15

    portals = {p.portal_key: p for p in list_portal_capabilities(db=db_session)}
    assert portals["greenhouse"].support_level == PortalSupportLevel.API_SUPPORTED.value
    assert portals["linkedin"].requires_auth is True
    assert portals["linkedin"].supports_auto_apply is False
    assert portals["glassdoor"].support_level == PortalSupportLevel.UNAVAILABLE.value
