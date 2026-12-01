"""Job portal capability registry, encrypted user OAuth/session credentials, and company career pages."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.user import new_uuid, utcnow


class PortalConfig(Base):
    """Registry declaring which portals/ATS platforms are supported, manual-only, or unavailable."""

    __tablename__ = "portal_configs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    portal_key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)  # portal | ats | career_page
    support_level: Mapped[str] = mapped_column(String(50), nullable=False)
    supports_search: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    supports_auto_apply: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    requires_auth: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rate_limit_rpm: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_globally_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class UserPortalCredential(Base):
    """Encrypted OAuth tokens / session state per user (never plaintext passwords)."""

    __tablename__ = "user_portal_credentials"
    __table_args__ = (
        UniqueConstraint("user_id", "portal_key", name="uq_user_portal_cred_user_portal"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    portal_key: Mapped[str] = mapped_column(String(80), nullable=False)
    auth_type: Mapped[str] = mapped_column(String(40), nullable=False)  # oauth | api_token | session
    encrypted_payload: Mapped[str] = mapped_column(Text, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    user = relationship("User", back_populates="portal_credentials")


class CompanyCareerSource(Base):
    """Configured company career pages & ATS boards (Greenhouse, Lever, Ashby, Workday, custom)."""

    __tablename__ = "company_career_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    company_name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    company_sector: Mapped[str | None] = mapped_column(String(80), nullable=True)
    career_url: Mapped[str] = mapped_column(String(500), nullable=False)
    ats_type: Mapped[str] = mapped_column(String(50), nullable=False)  # greenhouse | lever | ashby | custom
    board_token: Mapped[str | None] = mapped_column(String(150), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_crawled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
