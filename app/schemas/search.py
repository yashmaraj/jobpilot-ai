"""Pydantic v2 schemas for company sources, ordered job search runs, and unified results."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class CompanySourceCreate(BaseModel):
    company_name: str = Field(min_length=1, max_length=150)
    company_sector: str | None = Field(default=None, max_length=80)
    career_url: str = Field(min_length=8, max_length=500)
    ats_type: Literal["greenhouse", "lever", "ashby", "smartrecruiters", "custom"]
    board_token: str | None = Field(default=None, max_length=150)


class CompanySourceResponse(BaseModel):
    id: str
    company_name: str
    company_sector: str | None = None
    career_url: str
    ats_type: str
    board_token: str | None = None
    is_active: bool
    is_global: bool


class SearchRunRequest(BaseModel):
    resume_id: str | None = None
    portal_keys: list[str] | None = None


class SearchRunResponse(BaseModel):
    id: str
    status: str
    duration_days: int
    total_discovered: int
    total_duplicates_skipped: int
    sources_summary: dict[str, Any]
    started_at: datetime
    completed_at: datetime | None = None


class DirectJobImportRequest(BaseModel):
    job_url: str = Field(min_length=8, max_length=1000)
    portal_key: str = Field(default="company_career_page", max_length=80)
    company_name: str | None = Field(default=None, max_length=200)
    job_title: str | None = Field(default=None, max_length=250)
    location: str | None = Field(default=None, max_length=200)
    work_mode: str | None = None
    employment_type: str | None = None
    salary_text: str | None = None
    experience_required: str | None = None
    description_text: str | None = None


class JobSelectionRequest(BaseModel):
    job_ids: list[str]
    selected: bool = True


class DiscoveredJobResponse(BaseModel):
    id: str
    portal_key: str
    source_tier: str
    source_rank: int
    company_name: str
    job_title: str
    location: str
    work_mode: str
    employment_type: str
    salary_text: str | None = None
    experience_required: str | None = None
    apply_type: str
    job_url: str
    apply_url: str
    posted_at: datetime | None = None
    is_active: bool
    verification_status: str
    selected_for_apply: bool
    duplicate_status: str
    duplicate_review_required: bool
    match_score: float | None = None
    match_category: str | None = None
    application_status: str | None = None
    is_saved: bool = False
    discovered_at: datetime
