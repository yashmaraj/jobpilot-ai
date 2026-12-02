"""Export all ORM models so SQLAlchemy metadata and Alembic autogenerate discover them."""

from app.models.job import (
    Application,
    ApplicationAnswer,
    AutoApplyBatch,
    AutoApplyLog,
    DiscoveredJob,
    JobMatch,
    MissingInfoRequest,
    SavedJob,
    SearchRun,
)
from app.models.portal import CompanyCareerSource, PortalConfig, UserPortalCredential
from app.models.preference import JobPreference, PreferredLocation, PreferredRole
from app.models.resume import CandidateAnswer, CandidateProfile, Resume
from app.models.user import ActivityLog, AuditLog, AutomationSettings, User, UserSettings

__all__ = [
    "User",
    "AutomationSettings",
    "UserSettings",
    "AuditLog",
    "ActivityLog",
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
    "SavedJob",
    "JobMatch",
    "Application",
    "ApplicationAnswer",
    "MissingInfoRequest",
    "AutoApplyBatch",
    "AutoApplyLog",
]
