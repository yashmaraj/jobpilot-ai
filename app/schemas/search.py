"""Pydantic v2 schemas for company career sources, job search runs, and discovered jobs."""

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


class DiscoveredJobResponse(BaseModel):
    id: str
    portal_key: str
    company_name: str
    job_title: str
    location: str
    work_mode: str
    salary_text: str | None = None
    apply_type: str
    job_url: str
    apply_url: str
    posted_at: datetime | None = None
    is_active: bool
    discovered_at: datetime
