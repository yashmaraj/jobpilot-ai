"""Domain enums shared across database models, services, and API schemas."""

from enum import Enum


class WorkMode(str, Enum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"
    UNKNOWN = "unknown"


class SearchDurationDays(int, Enum):
    """Allowed vacancy search lookback windows (Question 3)."""

    LAST_1_WEEK = 7
    LAST_2_WEEKS = 14


class ResumeFileType(str, Enum):
    PDF = "pdf"
    DOCX = "docx"


class MatchCategory(str, Enum):
    EXCELLENT = "Excellent Match"
    GOOD = "Good Match"
    PARTIAL = "Partial Match"
    NOT_SUITABLE = "Not Suitable"


class ApplicationStatus(str, Enum):
    """Exact 11 lifecycle statuses required for application tracking."""

    DISCOVERED = "Discovered"
    MATCHED = "Matched"
    READY_TO_APPLY = "Ready to Apply"
    MISSING_INFORMATION = "Missing Information"
    AWAITING_USER_APPROVAL = "Awaiting User Approval"
    SUBMITTED = "Submitted"
    SUBMISSION_FAILED = "Submission Failed"
    CLOSED = "Closed"
    REJECTED = "Rejected"
    INTERVIEW = "Interview"
    SHORTLISTED = "Shortlisted"


class PortalSupportLevel(str, Enum):
    """Explicit capability status for every job portal / ATS connector."""

    API_SUPPORTED = "api_supported"
    PERMITTED_AUTOMATION = "permitted_automation"
    DISCOVERY_ONLY_MANUAL_APPLY = "discovery_only_manual_apply"
    REQUIRES_USER_AUTH = "requires_user_auth"
    UNAVAILABLE = "unavailable"


class ApplyWorkflowType(str, Enum):
    API = "api"
    EASY_APPLY = "easy_apply"
    EXTERNAL_ATS = "external_ats"
    MANUAL_ONLY = "manual_only"


class MissingInfoStatus(str, Enum):
    PENDING = "pending"
    ANSWERED = "answered"
    SKIPPED = "skipped"


class SearchRunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
