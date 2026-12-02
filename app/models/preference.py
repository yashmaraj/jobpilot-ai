"""Initial 3-question user preference models: locations/modes, job roles, and duration."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.user import new_uuid, utcnow


class JobPreference(Base):
    """Stores Question 3 (search duration: strictly 7 or 14 days) and setup state."""

    __tablename__ = "job_preferences"
    __table_args__ = (
        CheckConstraint("search_duration_days IN (7, 14)", name="ck_job_pref_duration_7_or_14"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    search_duration_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    experience_level: Mapped[str] = mapped_column(
        String(60), default="Fresher / Entry-Level", server_default="Fresher / Entry-Level", nullable=False
    )
    preferred_work_modes_json: Mapped[list] = mapped_column(
        JSON, default=lambda: ["remote", "hybrid", "onsite"], server_default='["remote", "hybrid", "onsite"]', nullable=False
    )
    employment_types_json: Mapped[list] = mapped_column(
        JSON, default=lambda: ["Full-time"], server_default='["Full-time"]', nullable=False
    )
    salary_expectation: Mapped[str | None] = mapped_column(String(120), nullable=True)
    preferred_skills_json: Mapped[list] = mapped_column(JSON, default=list, server_default="[]", nullable=False)
    setup_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    user = relationship("User", back_populates="job_preference")


class PreferredLocation(Base):
    """Question 1: Preferred cities/regions with per-location work modes (Remote/Hybrid/On-site)."""

    __tablename__ = "preferred_locations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    city_or_region: Mapped[str] = mapped_column(String(150), nullable=False)
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True)
    work_modes_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    priority_order: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    user = relationship("User", back_populates="preferred_locations")


class PreferredRole(Base):
    """Question 2: Selected, AI-suggested, and custom job roles with priority ranking."""

    __tablename__ = "preferred_roles"
    __table_args__ = (
        UniqueConstraint("user_id", "role_title", name="uq_preferred_roles_user_title"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_title: Mapped[str] = mapped_column(String(150), nullable=False)
    is_ai_suggested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    priority_rank: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user = relationship("User", back_populates="preferred_roles")
