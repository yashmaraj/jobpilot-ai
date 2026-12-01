"""Multi-resume upload, listing, replacement, and deletion REST endpoints."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.resume import Resume
from app.models.user import User
from app.schemas.resume import ResumeDetail, ResumeSummary, ResumeUpdateRequest
from app.services.resume_service import (
    create_resume_from_upload,
    delete_user_resume,
    get_user_resume_or_raise,
    list_user_resumes,
    replace_user_resume_file,
    update_user_resume,
)

router = APIRouter(prefix="/resumes", tags=["Resumes"])


def _to_summary(r: Resume) -> ResumeSummary:
    return ResumeSummary(
        id=r.id,
        title=r.title,
        original_filename=r.original_filename,
        file_type=r.file_type,
        file_size_bytes=r.file_size_bytes,
        is_primary=r.is_primary,
        is_active=r.is_active,
        has_raw_text=bool((r.raw_text or "").strip()),
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


def _to_detail(r: Resume) -> ResumeDetail:
    raw = r.raw_text or ""
    return ResumeDetail(
        id=r.id,
        title=r.title,
        original_filename=r.original_filename,
        file_type=r.file_type,
        file_size_bytes=r.file_size_bytes,
        is_primary=r.is_primary,
        is_active=r.is_active,
        has_raw_text=bool(raw.strip()),
        created_at=r.created_at,
        updated_at=r.updated_at,
        file_hash=r.file_hash,
        raw_text_preview=raw[:2000],
    )


@router.post("/upload", response_model=ResumeDetail, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    request: Request,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    is_primary: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResumeDetail:
    """Upload a PDF or DOCX resume for the authenticated user."""
    content = await file.read()
    ip = request.client.host if request.client else None
    try:
        resume = create_resume_from_upload(
            db,
            user=current_user,
            filename=file.filename or "resume.pdf",
            content=content,
            title=title,
            is_primary=is_primary,
            ip_address=ip,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_detail(resume)


@router.get("", response_model=list[ResumeSummary])
def list_resumes(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ResumeSummary]:
    """List all resumes owned by the authenticated user."""
    return [_to_summary(r) for r in list_user_resumes(db, user_id=current_user.id)]


@router.get("/{resume_id}", response_model=ResumeDetail)
def get_resume(
    resume_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResumeDetail:
    """Fetch a single resume owned by the authenticated user."""
    try:
        resume = get_user_resume_or_raise(db, user_id=current_user.id, resume_id=resume_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_detail(resume)


@router.put("/{resume_id}", response_model=ResumeSummary)
def update_resume(
    resume_id: str,
    payload: ResumeUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResumeSummary:
    """Update resume title, active status, or primary flag."""
    try:
        resume = update_user_resume(
            db,
            user_id=current_user.id,
            resume_id=resume_id,
            title=payload.title,
            is_primary=payload.is_primary,
            is_active=payload.is_active,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_summary(resume)


@router.post("/{resume_id}/replace", response_model=ResumeDetail)
async def replace_resume(
    resume_id: str,
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResumeDetail:
    """Replace an existing resume file with a new PDF or DOCX."""
    content = await file.read()
    ip = request.client.host if request.client else None
    try:
        resume = replace_user_resume_file(
            db,
            user=current_user,
            resume_id=resume_id,
            filename=file.filename or "resume.pdf",
            content=content,
            ip_address=ip,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_detail(resume)


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(
    resume_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete a resume and its isolated file from disk."""
    try:
        delete_user_resume(db, user_id=current_user.id, resume_id=resume_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
