"""Pydantic v2 schemas for multi-resume upload and management."""

from datetime import datetime

from pydantic import BaseModel, Field


class ResumeSummary(BaseModel):
    id: str
    title: str
    original_filename: str
    file_type: str
    file_size_bytes: int
    is_primary: bool
    is_active: bool
    has_raw_text: bool
    created_at: datetime
    updated_at: datetime


class ResumeDetail(ResumeSummary):
    file_hash: str
    raw_text_preview: str


class ResumeUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=150)
    is_primary: bool | None = None
    is_active: bool | None = None
