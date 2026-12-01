"""Pydantic v2 schemas for applications, missing info assistant, workflow, and dashboard."""

from datetime import datetime
from typing import Any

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
    automation_mode: str
    job_url: str
    apply_url: str
    confirmation_reference: str | None = None
    error_message: str | None = None
    submission_log: list[str] = Field(default_factory=list)
    updated_at: datetime


class ApplicationStatusUpdateRequest(BaseModel):
    status: ApplicationStatus
    confirmation_reference: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=500)


class DashboardOverviewResponse(BaseModel):
    total_jobs_discovered: int
    total_matching_jobs: int
    total_applications_submitted: int
    applications_pending: int
    applications_requiring_input: int
    applications_failed: int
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
