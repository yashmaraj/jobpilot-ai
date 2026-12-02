"""Pydantic v2 schemas for applications, Auto Apply batches, missing info, tracker, and backup."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.enums import ApplicationStatus


class MissingInfoRequestResponse(BaseModel):
    id: str
    application_id: str
    company_name: str
    job_title: str
    field_key: str
    question_text: str
    field_type: str
    options: list[str]
    reason_needed: str
    is_sensitive: bool
    status: str
    created_at: datetime


class MissingInfoAnswerRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=2000)
    save_to_profile: bool = True


class SavedCandidateAnswerResponse(BaseModel):
    id: str
    question_key: str
    question_text: str
    answer_value: str
    is_sensitive: bool
    user_confirmed_save: bool
    updated_at: datetime


class ApplicationResponse(BaseModel):
    id: str
    job_id: str
    resume_id: str | None = None
    resume_title: str | None = None
    company_name: str
    job_title: str
    location: str
    work_mode: str
    portal_key: str
    match_score: float
    vacancy_posted_at: datetime | None = None
    applied_at: datetime | None = None
    status: str
    tracker_status: str
    automation_mode: str
    job_url: str
    apply_url: str
    confirmation_reference: str | None = None
    error_message: str | None = None
    notes: str | None = None
    submission_log: list[str] = Field(default_factory=list)
    updated_at: datetime


class ApplicationStatusUpdateRequest(BaseModel):
    status: ApplicationStatus
    confirmation_reference: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=1000)


class DashboardOverviewResponse(BaseModel):
    total_jobs_discovered: int
    total_matching_jobs: int
    already_applied_jobs: int = 0
    selected_jobs: int = 0
    total_applications_submitted: int
    applications_pending: int
    applications_requiring_input: int
    applications_failed: int
    interviews: int = 0
    offers_received: int = 0
    duplicate_jobs_skipped: int
    jobs_by_location: dict[str, int]
    jobs_by_work_mode: dict[str, int]
    jobs_by_role: dict[str, int]
    jobs_by_portal: dict[str, int]


class WorkflowStartRequest(BaseModel):
    resume_id: str | None = None


class WorkflowStartResponse(BaseModel):
    search_run_id: str
    discovered: int
    duplicates_skipped: int
    matched: int
    submitted: int
    awaiting_approval: int
    missing_information: int
    failed: int


class AutoApplyStartRequest(BaseModel):
    job_ids: list[str] | None = None
    authorized_by_user: bool = False
    background: bool = True


class AutoApplyControlRequest(BaseModel):
    action: Literal["pause", "resume", "stop"]


class AutoApplyBatchResponse(BaseModel):
    id: str
    status: str
    total_selected: int
    completed_count: int
    failed_count: int
    requires_input_count: int
    skipped_count: int
    current_job_id: str | None = None
    current_job_label: str | None = None
    started_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class UserSettingsUpdateRequest(BaseModel):
    notification_preferences: dict[str, Any] | None = None
    auto_apply_preferences: dict[str, Any] | None = None
    other_settings: dict[str, Any] | None = None
