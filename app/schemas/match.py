"""Pydantic v2 schemas for intelligent job matching and ranking."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class RunMatchingRequest(BaseModel):
    resume_id: str | None = None


class JobMatchResponse(BaseModel):
    id: str
    job_id: str
    resume_id: str
    company_name: str
    job_title: str
    location: str
    work_mode: str
    portal_key: str
    job_url: str
    apply_url: str
    match_score: float
    match_category: str
    eligibility_passed: bool
    eligibility_notes: str | None = None
    score_breakdown: dict[str, Any]
    match_reasons: list[str]
    missing_skills: list[str]
    created_at: datetime


class MatchingSummaryResponse(BaseModel):
    total_evaluated: int
    excellent_count: int
    good_count: int
    partial_count: int
    not_suitable_count: int
    matches: list[JobMatchResponse]
