"""User, automation settings, and audit log ORM models."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    """Registered platform user with isolated candidate, resume, and application data."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    resumes = relationship("Resume", back_populates="user", cascade="all, delete-orphan")
    candidate_profiles = relationship(
        "CandidateProfile", back_populates="user", cascade="all, delete-orphan"
    )
    candidate_answers = relationship(
        "CandidateAnswer", back_populates="user", cascade="all, delete-orphan"
    )
    job_preference = relationship(
        "JobPreference", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    preferred_locations = relationship(
        "PreferredLocation", back_populates="user", cascade="all, delete-orphan"
    )
    preferred_roles = relationship(
        "PreferredRole", back_populates="user", cascade="all, delete-orphan"
    )
    automation_settings = relationship(
        "AutomationSettings", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    portal_credentials = relationship(
        "UserPortalCredential", back_populates="user", cascade="all, delete-orphan"
    )
    search_runs = relationship("SearchRun", back_populates="user", cascade="all, delete-orphan")
    discovered_jobs = relationship(
        "DiscoveredJob", back_populates="user", cascade="all, delete-orphan"
    )
    applications = relationship("Application", back_populates="user", cascade="all, delete-orphan")
    audit_logs = relationship("AuditLog", back_populates="user", cascade="all, delete-orphan")
    saved_jobs = relationship("SavedJob", back_populates="user", cascade="all, delete-orphan")
    user_settings = relationship(
        "UserSettings", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    activity_logs = relationship("ActivityLog", back_populates="user", cascade="all, delete-orphan")
    auto_apply_batches = relationship(
        "AutoApplyBatch", back_populates="user", cascade="all, delete-orphan"
    )


class AutomationSettings(Base):
    """Per-user safety controls and local AI / automation configuration."""

    __tablename__ = "automation_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    auto_submit_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    require_approval_before_submit: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    min_match_score_to_apply: Mapped[int] = mapped_column(Integer, default=65, nullable=False)
    max_applications_per_day: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    llm_provider: Mapped[str] = mapped_column(String(50), default="ollama", nullable=False)
    ollama_base_url: Mapped[str] = mapped_column(
        String(255), default="http://localhost:11434", nullable=False
    )
    ollama_model: Mapped[str] = mapped_column(String(100), default="llama3.1:8b", nullable=False)
    gemini_model: Mapped[str] = mapped_column(String(100), default="gemini-2.5-pro", nullable=False)
    gemini_api_key_encrypted: Mapped[str | None] = mapped_column(String(500), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    user = relationship("User", back_populates="automation_settings")


class AuditLog(Base):
    """Immutable per-user audit trail for security-sensitive actions and submissions."""

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user = relationship("User", back_populates="audit_logs")


class UserSettings(Base):
    """Centralized user preferences for notifications, auto-apply permissions, and UI controls."""

    __tablename__ = "user_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    notification_preferences_json: Mapped[dict] = mapped_column(
        JSON, default=lambda: {"email_digest": False, "in_app_alerts": True, "missing_info_alerts": True},
        nullable=False,
    )
    auto_apply_preferences_json: Mapped[dict] = mapped_column(
        JSON, default=lambda: {"sequential_delay_sec": 1, "require_explicit_batch_auth": True},
        nullable=False,
    )
    other_settings_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    user = relationship("User", back_populates="user_settings")


class ActivityLog(Base):
    """High-level user-facing activity stream across all platform modules."""

    __tablename__ = "activity_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    activity_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    activity_description: Mapped[str] = mapped_column(String(500), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user = relationship("User", back_populates="activity_logs")
