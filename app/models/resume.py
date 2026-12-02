"""Resume storage, parsed candidate profiles, and encrypted reusable answers."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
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
from app.models.user import new_uuid, utcnow


class Resume(Base):
    """Uploaded user resume (PDF or DOCX) with isolated file path and raw extracted text."""

    __tablename__ = "resumes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    file_type: Mapped[str] = mapped_column(String(10), nullable=False)  # pdf | docx
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    user = relationship("User", back_populates="resumes")
    candidate_profile = relationship(
        "CandidateProfile", back_populates="resume", uselist=False, cascade="all, delete-orphan"
    )


class CandidateProfile(Base):
    """Structured candidate profile parsed from a specific resume (supports multiple profiles)."""

    __tablename__ = "candidate_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resume_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("resumes.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    full_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    location: Mapped[str | None] = mapped_column(String(150), nullable=True)
    headline: Mapped[str | None] = mapped_column(String(255), nullable=True)
    current_job_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_experience_years: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    college: Mapped[str | None] = mapped_column(String(255), nullable=True)
    graduation_year: Mapped[str | None] = mapped_column(String(40), nullable=True)

    education_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    experience_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    projects_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    skills_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    programming_languages_json: Mapped[list] = mapped_column(JSON, default=list, server_default="[]", nullable=False)
    frameworks_json: Mapped[list] = mapped_column(JSON, default=list, server_default="[]", nullable=False)
    tools_json: Mapped[list] = mapped_column(JSON, default=list, server_default="[]", nullable=False)
    spoken_languages_json: Mapped[list] = mapped_column(JSON, default=list, server_default="[]", nullable=False)
    certifications_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    links_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    suggested_roles_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)

    parsed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    user = relationship("User", back_populates="candidate_profiles")
    resume = relationship("Resume", back_populates="candidate_profile")


class CandidateAnswer(Base):
    """Verified candidate screening answers saved with explicit consent (encrypted at rest)."""

    __tablename__ = "candidate_answers"
    __table_args__ = (
        UniqueConstraint("user_id", "question_key", name="uq_candidate_answers_user_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_key: Mapped[str] = mapped_column(String(120), nullable=False)
    question_text: Mapped[str] = mapped_column(String(500), nullable=False)
    answer_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    user_confirmed_save: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    source: Mapped[str] = mapped_column(String(50), default="user_input", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    user = relationship("User", back_populates="candidate_answers")
