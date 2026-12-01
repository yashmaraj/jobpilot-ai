"""Export all ORM models so SQLAlchemy metadata and Alembic autogenerate discover them."""

from app.models.job import (
    Application,
    DiscoveredJob,
    JobMatch,
    MissingInfoRequest,
    SearchRun,
)
from app.models.portal import CompanyCareerSource, PortalConfig, UserPortalCredential
from app.models.preference import JobPreference, PreferredLocation, PreferredRole
from app.models.resume import CandidateAnswer, CandidateProfile, Resume
from app.models.user import AuditLog, AutomationSettings, User

__all__ = [
    "User",
    "AutomationSettings",
    "AuditLog",
    "Resume",
    "CandidateProfile",
    "CandidateAnswer",
    "JobPreference",
    "PreferredLocation",
    "PreferredRole",
    "PortalConfig",
    "UserPortalCredential",
    "CompanyCareerSource",
    "SearchRun",
    "DiscoveredJob",
    "JobMatch",
    "Application",
    "MissingInfoRequest",
]
