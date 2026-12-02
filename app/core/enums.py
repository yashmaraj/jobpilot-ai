"""Domain enums shared across database models, services, and API schemas."""

from enum import Enum


class WorkMode(str, Enum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"
    UNKNOWN = "unknown"


class SearchDurationDays(int, Enum):
    """Allowed vacancy search lookback windows."""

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
    """Unified application statuses covering tracker & pipeline lifecycles."""

    # Tracker required statuses (Section 13)
    PENDING = "Pending"
    IN_PROGRESS = "In Progress"
    APPLIED_SUCCESSFULLY = "Applied Successfully"
    REQUIRES_MANUAL_ACTION = "Requires Manual Action"
    FAILED = "Failed"
    SKIPPED = "Skipped"
    ALREADY_APPLIED = "Already Applied"
    REJECTED = "Rejected"
    INTERVIEW = "Interview"
    OFFER_RECEIVED = "Offer Received"

    # Legacy / fine-grained workflow statuses preserved for backward compatibility
    DISCOVERED = "Discovered"
    MATCHED = "Matched"
    READY_TO_APPLY = "Ready to Apply"
    MISSING_INFORMATION = "Missing Information"
    AWAITING_USER_APPROVAL = "Awaiting User Approval"
    SUBMITTED = "Submitted"
    SUBMISSION_FAILED = "Submission Failed"
    CLOSED = "Closed"
    SHORTLISTED = "Shortlisted"


TRACKER_DISPLAY_STATUSES: list[str] = [
    ApplicationStatus.PENDING.value,
    ApplicationStatus.IN_PROGRESS.value,
    ApplicationStatus.APPLIED_SUCCESSFULLY.value,
    ApplicationStatus.REQUIRES_MANUAL_ACTION.value,
    ApplicationStatus.FAILED.value,
    ApplicationStatus.SKIPPED.value,
    ApplicationStatus.ALREADY_APPLIED.value,
    ApplicationStatus.REJECTED.value,
    ApplicationStatus.INTERVIEW.value,
    ApplicationStatus.OFFER_RECEIVED.value,
]

SUCCESSFUL_APPLIED_STATUSES: set[str] = {
    ApplicationStatus.SUBMITTED.value,
    ApplicationStatus.APPLIED_SUCCESSFULLY.value,
    ApplicationStatus.INTERVIEW.value,
    ApplicationStatus.SHORTLISTED.value,
    ApplicationStatus.OFFER_RECEIVED.value,
}


def to_tracker_status(raw_status: str) -> str:
    """Map fine-grained pipeline status to the 10 standard Application Tracker statuses."""
    mapping = {
        ApplicationStatus.DISCOVERED.value: ApplicationStatus.PENDING.value,
        ApplicationStatus.MATCHED.value: ApplicationStatus.PENDING.value,
        ApplicationStatus.READY_TO_APPLY.value: ApplicationStatus.PENDING.value,
        ApplicationStatus.MISSING_INFORMATION.value: ApplicationStatus.REQUIRES_MANUAL_ACTION.value,
        ApplicationStatus.AWAITING_USER_APPROVAL.value: ApplicationStatus.REQUIRES_MANUAL_ACTION.value,
        ApplicationStatus.SUBMITTED.value: ApplicationStatus.APPLIED_SUCCESSFULLY.value,
        ApplicationStatus.SUBMISSION_FAILED.value: ApplicationStatus.FAILED.value,
        ApplicationStatus.CLOSED.value: ApplicationStatus.SKIPPED.value,
        ApplicationStatus.SHORTLISTED.value: ApplicationStatus.INTERVIEW.value,
    }
    return mapping.get(raw_status, raw_status)


class PortalSupportLevel(str, Enum):
    """Explicit capability status for every job portal / ATS connector."""

    API_SUPPORTED = "api_supported"
    PERMITTED_AUTOMATION = "permitted_automation"
    DISCOVERY_ONLY_MANUAL_APPLY = "discovery_only_manual_apply"
    REQUIRES_USER_AUTH = "requires_user_auth"
    UNAVAILABLE = "unavailable"


class SourceTier(str, Enum):
    PRIMARY = "primary"
    SECONDARY = "secondary"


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


class AutoApplyBatchStatus(str, Enum):
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    COMPLETED = "completed"
