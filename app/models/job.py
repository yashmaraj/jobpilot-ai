"""Search runs, discovered vacancies, AI match scores, applications, and missing info requests."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.enums import (
    ApplicationStatus,
    AutoApplyBatchStatus,
    MissingInfoStatus,
    SearchRunStatus,
    SourceTier,
)
from app.models.user import new_uuid, utcnow


class SearchRun(Base):
    """Tracks each execution of the 'Start AI Job Search & Apply' workflow."""

    __tablename__ = "search_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resume_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resumes.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(30), default=SearchRunStatus.PENDING.value, nullable=False
    )
    duration_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    total_discovered: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_duplicates_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_matched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_submitted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    search_filters_json: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}", nullable=False)
    sources_summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user = relationship("User", back_populates="search_runs")
    discovered_jobs = relationship("DiscoveredJob", back_populates="search_run")


class DiscoveredJob(Base):
    """Active job vacancy discovered for a specific user (isolated & deduplicated per user)."""

    __tablename__ = "discovered_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "dedupe_hash", name="uq_discovered_jobs_user_dedupe"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    search_run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("search_runs.id", ondelete="SET NULL"), nullable=True
    )
    portal_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    source_tier: Mapped[str] = mapped_column(
        String(20), default=SourceTier.PRIMARY.value, server_default="primary", nullable=False, index=True
    )
    source_rank: Mapped[int] = mapped_column(Integer, default=6, server_default="6", nullable=False)
    external_job_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dedupe_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    company_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    job_title: Mapped[str] = mapped_column(String(250), nullable=False, index=True)
    location: Mapped[str] = mapped_column(String(200), nullable=False)
    work_mode: Mapped[str] = mapped_column(String(30), default="unknown", nullable=False)
    employment_type: Mapped[str] = mapped_column(
        String(40), default="Full-time", server_default="Full-time", nullable=False
    )
    salary_text: Mapped[str | None] = mapped_column(String(150), nullable=True)
    experience_required: Mapped[str | None] = mapped_column(String(120), nullable=True)
    description_text: Mapped[str] = mapped_column(Text, nullable=False)
    requirements_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    required_skills_json: Mapped[list] = mapped_column(JSON, default=list, server_default="[]", nullable=False)

    job_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    apply_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    apply_type: Mapped[str] = mapped_column(String(40), default="manual_only", nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(40), default="verified_active", server_default="verified_active", nullable=False
    )
    selected_for_apply: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    duplicate_status: Mapped[str] = mapped_column(
        String(40), default="unique", server_default="unique", nullable=False
    )
    duplicate_review_required: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )

    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user = relationship("User", back_populates="discovered_jobs")
    search_run = relationship("SearchRun", back_populates="discovered_jobs")
    matches = relationship("JobMatch", back_populates="job", cascade="all, delete-orphan")
    applications = relationship("Application", back_populates="job", cascade="all, delete-orphan")


class JobMatch(Base):
    """Resume-to-vacancy matching score (0-100), category, and eligibility breakdown."""

    __tablename__ = "job_matches"
    __table_args__ = (
        CheckConstraint("match_score >= 0 AND match_score <= 100", name="ck_job_match_score_range"),
        UniqueConstraint("user_id", "job_id", "resume_id", name="uq_job_match_user_job_resume"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("discovered_jobs.id", ondelete="CASCADE"), nullable=False
    )
    resume_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False
    )
    match_score: Mapped[float] = mapped_column(Float, nullable=False)
    match_category: Mapped[str] = mapped_column(String(40), nullable=False)
    eligibility_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    eligibility_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    score_breakdown_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    match_reasons_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    missing_skills_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    job = relationship("DiscoveredJob", back_populates="matches")


class Application(Base):
    """Application tracking record with duplicate prevention and strict 11-status lifecycle."""

    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("user_id", "job_dedupe_hash", name="uq_applications_user_job_dedupe"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("discovered_jobs.id", ondelete="CASCADE"), nullable=False
    )
    resume_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("resumes.id", ondelete="SET NULL"), nullable=True
    )
    match_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("job_matches.id", ondelete="SET NULL"), nullable=True
    )
    job_dedupe_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    # Snapshot columns for fast Dashboard Application History table queries
    company_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    job_title: Mapped[str] = mapped_column(String(250), nullable=False, index=True)
    location: Mapped[str] = mapped_column(String(200), nullable=False)
    work_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    portal_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    job_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    apply_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    match_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    vacancy_posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    status: Mapped[str] = mapped_column(
        String(40), default=ApplicationStatus.DISCOVERED.value, nullable=False, index=True
    )
    automation_mode: Mapped[str] = mapped_column(String(30), default="assisted", nullable=False)
    confirmation_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    confirmation_screenshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    submission_log_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    user = relationship("User", back_populates="applications")
    job = relationship("DiscoveredJob", back_populates="applications")
    missing_info_requests = relationship(
        "MissingInfoRequest", back_populates="application", cascade="all, delete-orphan"
    )


class MissingInfoRequest(Base):
    """Paused application screening questions awaiting verified user input."""

    __tablename__ = "missing_info_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    application_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_key: Mapped[str] = mapped_column(String(120), nullable=False)
    question_text: Mapped[str] = mapped_column(String(500), nullable=False)
    field_type: Mapped[str] = mapped_column(String(30), default="text", nullable=False)
    options_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    reason_needed: Mapped[str] = mapped_column(Text, nullable=False)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), default=MissingInfoStatus.PENDING.value, nullable=False, index=True
    )
    provided_answer_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    save_to_profile: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    application = relationship("Application", back_populates="missing_info_requests")


class SavedJob(Base):
    """Bookmarked / shortlisted jobs saved by the user for later review or Auto Apply."""

    __tablename__ = "saved_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_saved_jobs_user_job"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("discovered_jobs.id", ondelete="CASCADE"), nullable=False
    )
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user = relationship("User", back_populates="saved_jobs")
    job = relationship("DiscoveredJob")


class ApplicationAnswer(Base):
    """Per-application and reusable answers stored encrypted at rest."""

    __tablename__ = "application_answers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    application_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=True, index=True
    )
    question_key: Mapped[str] = mapped_column(String(120), nullable=False)
    question: Mapped[str] = mapped_column(String(500), nullable=False)
    answer_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AutoApplyBatch(Base):
    """Tracks real sequential Auto Apply execution with live progress, Pause, Resume, and Stop."""

    __tablename__ = "auto_apply_batches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(30), default=AutoApplyBatchStatus.RUNNING.value, nullable=False, index=True
    )
    authorized_by_user: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    selected_job_ids_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    total_selected: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    requires_input_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    current_job_label: Mapped[str | None] = mapped_column(String(300), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user = relationship("User", back_populates="auto_apply_batches")


class AutoApplyLog(Base):
    """Detailed per-job sequential execution audit logs during Auto Apply."""

    __tablename__ = "auto_apply_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    batch_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("auto_apply_batches.id", ondelete="SET NULL"), nullable=True, index=True
    )
    application_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=True, index=True
    )
    job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("discovered_jobs.id", ondelete="CASCADE"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    execution_status: Mapped[str] = mapped_column(String(40), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
