"""Pydantic v2 schemas for the exact 3-question initial preferences setup."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

AllowedWorkMode = Literal["remote", "hybrid", "onsite"]


class LocationPreferenceCreate(BaseModel):
    city_or_region: str = Field(min_length=1, max_length=150)
    state: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    work_modes: list[AllowedWorkMode] = Field(min_length=1)
    priority_order: int = Field(default=1, ge=1, le=100)

    @field_validator("work_modes")
    @classmethod
    def deduplicate_modes(cls, value: list[AllowedWorkMode]) -> list[AllowedWorkMode]:
        seen: list[AllowedWorkMode] = []
        for mode in value:
            if mode not in seen:
                seen.append(mode)
        return seen


class LocationPreferenceUpdate(BaseModel):
    city_or_region: str | None = Field(default=None, min_length=1, max_length=150)
    state: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    work_modes: list[AllowedWorkMode] | None = Field(default=None, min_length=1)
    priority_order: int | None = Field(default=None, ge=1, le=100)


class LocationPreferenceResponse(BaseModel):
    id: str
    city_or_region: str
    state: str | None = None
    country: str | None = None
    work_modes: list[str]
    priority_order: int
    created_at: datetime


class RolePreferenceInput(BaseModel):
    role_title: str = Field(min_length=2, max_length=150)
    is_ai_suggested: bool = False
    priority_rank: int = Field(default=1, ge=1, le=100)
    is_active: bool = True


class RolePreferenceResponse(BaseModel):
    id: str
    role_title: str
    is_ai_suggested: bool
    priority_rank: int
    is_active: bool


class DurationPreferenceUpdate(BaseModel):
    """Question 3 allows strictly 7 (Last 1 Week) or 14 (Last 2 Weeks)."""

    search_duration_days: Literal[7, 14]


class ExtendedJobPreferencesUpdate(BaseModel):
    """Additional Job Preferences criteria: Experience Level, Work Mode, Employment Type, Salary, Skills."""

    experience_level: str | None = Field(default=None, max_length=60)
    preferred_work_modes: list[AllowedWorkMode] | None = None
    employment_types: list[str] | None = None
    salary_expectation: str | None = Field(default=None, max_length=120)
    preferred_skills: list[str] | None = None


class ThreeQuestionSetupRequest(BaseModel):
    """Complete 3-question setup payload submitted together or step-by-step."""

    locations: list[LocationPreferenceCreate] = Field(min_length=1)
    roles: list[RolePreferenceInput] = Field(min_length=1)
    search_duration_days: Literal[7, 14]
    experience_level: str = "Fresher / Entry-Level"
    preferred_work_modes: list[AllowedWorkMode] = Field(default_factory=lambda: ["remote", "hybrid", "onsite"])
    employment_types: list[str] = Field(default_factory=lambda: ["Full-time"])
    salary_expectation: str | None = None
    preferred_skills: list[str] = Field(default_factory=list)


class PreferencesSummaryResponse(BaseModel):
    question_1_prompt: str = "Where would you like to work, and which work modes do you prefer?"
    question_2_prompt: str = "Which job roles are you interested in?"
    question_3_prompt: str = "How far back should I search for job vacancies?"
    locations: list[LocationPreferenceResponse]
    roles: list[RolePreferenceResponse]
    ai_suggested_roles: list[str]
    search_duration_days: int
    experience_level: str
    preferred_work_modes: list[str]
    employment_types: list[str]
    salary_expectation: str | None = None
    preferred_skills: list[str]
    setup_completed: bool
    ready_for_workflow: bool
