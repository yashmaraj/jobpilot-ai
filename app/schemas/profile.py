"""Pydantic v2 schemas for parsed Candidate Profiles and AI/Automation Settings."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class CandidateProfileResponse(BaseModel):
    id: str
    user_id: str
    resume_id: str
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    headline: str | None = None
    current_job_title: str | None = None
    summary: str | None = None
    total_experience_years: float = 0.0
    college: str | None = None
    graduation_year: str | None = None
    education: list[dict[str, Any]] = Field(default_factory=list)
    experience: list[dict[str, Any]] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    programming_languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    spoken_languages: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    links: dict[str, Any] = Field(default_factory=dict)
    suggested_roles: list[str] = Field(default_factory=list)
    parser_mode: str = "rule_based"
    parsed_at: datetime
    updated_at: datetime


class CandidateProfileUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, max_length=150)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    location: str | None = Field(default=None, max_length=150)
    headline: str | None = Field(default=None, max_length=255)
    current_job_title: str | None = Field(default=None, max_length=200)
    summary: str | None = None
    total_experience_years: float | None = Field(default=None, ge=0.0, le=50.0)
    college: str | None = Field(default=None, max_length=255)
    graduation_year: str | None = Field(default=None, max_length=40)
    skills: list[str] | None = None
    programming_languages: list[str] | None = None
    frameworks: list[str] | None = None
    tools: list[str] | None = None
    spoken_languages: list[str] | None = None
    certifications: list[str] | None = None
    links: dict[str, Any] | None = None


class AutomationSettingsResponse(BaseModel):
    auto_submit_enabled: bool
    require_approval_before_submit: bool
    min_match_score_to_apply: int
    max_applications_per_day: int
    llm_provider: str
    ollama_base_url: str
    ollama_model: str
    gemini_model: str
    has_gemini_api_key: bool


class AutomationSettingsUpdateRequest(BaseModel):
    auto_submit_enabled: bool | None = None
    require_approval_before_submit: bool | None = None
    min_match_score_to_apply: int | None = Field(default=None, ge=0, le=100)
    max_applications_per_day: int | None = Field(default=None, ge=1, le=100)
    llm_provider: str | None = Field(default=None, pattern="^(ollama|gemini|rule_only)$")
    ollama_base_url: str | None = None
    ollama_model: str | None = None
    gemini_model: str | None = None
    gemini_api_key: str | None = None
