"""Authentication, user isolation, audit logging, and account deletion service."""

import shutil

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password, verify_password
from app.models.preference import JobPreference
from app.models.user import AuditLog, AutomationSettings, User


def record_audit_log(
    db: Session,
    *,
    user_id: str,
    action: str,
    entity_type: str,
    entity_id: str | None = None,
    details: dict | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    """Append an immutable audit log entry for a user action."""
    entry = AuditLog(
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details_json=details or {},
        ip_address=ip_address,
    )
    db.add(entry)
    return entry


def register_user(
    db: Session,
    *,
    email: str,
    password: str,
    full_name: str,
    ip_address: str | None = None,
) -> tuple[User, str]:
    """Register a new user with default preferences and automation safety settings."""
    normalized_email = email.strip().lower()
    existing = db.scalar(select(User).where(User.email == normalized_email))
    if existing is not None:
        raise ValueError("An account with this email already exists.")

    settings = get_settings()
    user = User(
        email=normalized_email,
        password_hash=hash_password(password),
        full_name=full_name.strip(),
        is_active=True,
    )
    db.add(user)
    db.flush()

    db.add(
        AutomationSettings(
            user_id=user.id,
            auto_submit_enabled=settings.default_auto_submit,
            require_approval_before_submit=True,
            min_match_score_to_apply=settings.default_min_match_score,
            max_applications_per_day=settings.default_max_applications_per_day,
            llm_provider=settings.llm_provider,
            ollama_base_url=settings.ollama_base_url,
            ollama_model=settings.ollama_model,
            gemini_model=settings.gemini_model,
        )
    )
    db.add(JobPreference(user_id=user.id, search_duration_days=7, setup_completed=False))
    record_audit_log(
        db,
        user_id=user.id,
        action="user_registered",
        entity_type="user",
        entity_id=user.id,
        details={"email": normalized_email},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, {"email": user.email})
    return user, token


def authenticate_user(
    db: Session,
    *,
    email: str,
    password: str,
    ip_address: str | None = None,
) -> tuple[User, str]:
    """Validate email/password credentials and return the User and JWT access token."""
    normalized_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None or not verify_password(password, user.password_hash):
        raise PermissionError("Invalid email or password.")
    if not user.is_active:
        raise PermissionError("User account is disabled.")

    record_audit_log(
        db,
        user_id=user.id,
        action="user_login",
        entity_type="user",
        entity_id=user.id,
        ip_address=ip_address,
    )
    db.commit()

    token = create_access_token(user.id, {"email": user.email})
    return user, token


def delete_user_account(db: Session, *, user: User) -> None:
    """Permanently delete a user's stored files and all cascaded database records."""
    settings = get_settings()
    user_resume_dir = settings.resumes_dir / user.id
    if user_resume_dir.exists():
        shutil.rmtree(user_resume_dir, ignore_errors=True)

    user_shots_dir = settings.screenshots_dir / user.id
    if user_shots_dir.exists():
        shutil.rmtree(user_shots_dir, ignore_errors=True)

    db.delete(user)
    db.commit()
