"""Secure multi-resume upload, validation, PDF/DOCX text extraction, and management."""

import hashlib
import io
import uuid
from pathlib import Path

from docx import Document
from pypdf import PdfReader
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.enums import ResumeFileType
from app.models.resume import Resume
from app.models.user import User
from app.services.auth_service import record_audit_log


ALLOWED_EXTENSIONS = {".pdf": ResumeFileType.PDF.value, ".docx": ResumeFileType.DOCX.value}


def detect_resume_file_type(filename: str, content: bytes) -> str:
    """Validate extension and file header magic bytes to ensure valid PDF or DOCX."""
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported resume format. Only PDF and DOCX files are accepted.")

    if ext == ".pdf":
        if not content.lstrip()[:5].startswith(b"%PDF-"):
            raise ValueError("File does not appear to be a valid PDF document.")
        return ResumeFileType.PDF.value

    # DOCX is a ZIP container starting with PK\x03\x04
    if not content.startswith(b"PK"):
        raise ValueError("File does not appear to be a valid DOCX document.")
    return ResumeFileType.DOCX.value


def extract_raw_text(content: bytes, file_type: str) -> str:
    """Extract clean plain text (plus embedded hyperlink URIs) from PDF or DOCX bytes."""
    if file_type == ResumeFileType.PDF.value:
        reader = PdfReader(io.BytesIO(content))
        pages: list[str] = []
        uris: list[str] = []
        for page in reader.pages:
            page_text = (page.extract_text() or "").strip()
            if page_text:
                pages.append(page_text)
            annots = page.get("/Annots") or []
            for annot_ref in annots:
                try:
                    annot = annot_ref.get_object()
                    action = annot.get("/A") or {}
                    uri = action.get("/URI")
                    if uri and isinstance(uri, str) and uri.startswith(("http://", "https://", "mailto:")):
                        if not uri.startswith("mailto:") and uri not in uris:
                            uris.append(uri)
                except Exception:
                    continue
        text = "\n\n".join(pages).strip()
        if uris:
            missing_uris = [u for u in uris if u not in text]
            if missing_uris:
                text = f"{text}\n\nLinks: {' | '.join(missing_uris)}".strip()
        return text

    if file_type == ResumeFileType.DOCX.value:
        doc = Document(io.BytesIO(content))
        parts: list[str] = []
        for para in doc.paragraphs:
            line = para.text.strip()
            if line:
                parts.append(line)
        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        return "\n".join(parts).strip()

    raise ValueError(f"Unsupported file type: {file_type}")


def _write_isolated_resume_file(user_id: str, resume_id: str, file_type: str, content: bytes) -> Path:
    """Store uploaded resume inside an isolated per-user directory."""
    settings = get_settings()
    user_dir = settings.resumes_dir / user_id
    user_dir.mkdir(parents=True, exist_ok=True)
    target = user_dir / f"{resume_id}.{file_type}"
    target.write_bytes(content)
    return target


def create_resume_from_upload(
    db: Session,
    *,
    user: User,
    filename: str,
    content: bytes,
    title: str | None = None,
    is_primary: bool | None = None,
    ip_address: str | None = None,
) -> Resume:
    """Validate, extract text, persist file in per-user storage, and save Resume row."""
    settings = get_settings()
    max_bytes = settings.max_resume_size_mb * 1024 * 1024
    if not content:
        raise ValueError("Uploaded resume file is empty.")
    if len(content) > max_bytes:
        raise ValueError(f"Resume file exceeds maximum size of {settings.max_resume_size_mb} MB.")

    file_type = detect_resume_file_type(filename, content)
    raw_text = extract_raw_text(content, file_type)
    file_hash = hashlib.sha256(content).hexdigest()

    existing_count = len(db.scalars(select(Resume.id).where(Resume.user_id == user.id)).all())
    should_be_primary = True if (existing_count == 0 or is_primary is True) else False
    if should_be_primary:
        db.execute(update(Resume).where(Resume.user_id == user.id).values(is_primary=False))

    resume_id = str(uuid.uuid4())
    safe_original_name = Path(filename).name[:255]
    derived_title = (title or Path(safe_original_name).stem or "My Resume").strip()[:150]
    stored_path = _write_isolated_resume_file(user.id, resume_id, file_type, content)

    resume = Resume(
        id=resume_id,
        user_id=user.id,
        title=derived_title,
        original_filename=safe_original_name,
        file_path=str(stored_path),
        file_type=file_type,
        file_hash=file_hash,
        file_size_bytes=len(content),
        raw_text=raw_text,
        is_primary=should_be_primary,
        is_active=True,
    )
    db.add(resume)
    record_audit_log(
        db,
        user_id=user.id,
        action="resume_uploaded",
        entity_type="resume",
        entity_id=resume_id,
        details={"filename": safe_original_name, "file_type": file_type, "size_bytes": len(content)},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(resume)
    return resume


def list_user_resumes(db: Session, *, user_id: str) -> list[Resume]:
    """List resumes strictly scoped to the authenticated user."""
    return list(
        db.scalars(
            select(Resume)
            .where(Resume.user_id == user_id)
            .order_by(Resume.is_primary.desc(), Resume.created_at.desc())
        ).all()
    )


def get_user_resume_or_raise(db: Session, *, user_id: str, resume_id: str) -> Resume:
    """Fetch a resume only if it belongs to the specified user."""
    resume = db.scalar(
        select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
    )
    if resume is None:
        raise LookupError("Resume not found.")
    return resume


def update_user_resume(
    db: Session,
    *,
    user_id: str,
    resume_id: str,
    title: str | None = None,
    is_primary: bool | None = None,
    is_active: bool | None = None,
) -> Resume:
    """Update resume title, active flag, or primary selection for a user."""
    resume = get_user_resume_or_raise(db, user_id=user_id, resume_id=resume_id)
    if title is not None:
        resume.title = title.strip()
    if is_active is not None:
        resume.is_active = is_active
    if is_primary is True:
        db.execute(update(Resume).where(Resume.user_id == user_id).values(is_primary=False))
        resume.is_primary = True
    elif is_primary is False:
        resume.is_primary = False
    db.commit()
    db.refresh(resume)
    return resume


def replace_user_resume_file(
    db: Session,
    *,
    user: User,
    resume_id: str,
    filename: str,
    content: bytes,
    ip_address: str | None = None,
) -> Resume:
    """Replace an existing resume file with a new PDF or DOCX while preserving its ID."""
    resume = get_user_resume_or_raise(db, user_id=user.id, resume_id=resume_id)
    settings = get_settings()
    if not content:
        raise ValueError("Uploaded resume file is empty.")
    if len(content) > settings.max_resume_size_mb * 1024 * 1024:
        raise ValueError(f"Resume file exceeds maximum size of {settings.max_resume_size_mb} MB.")

    file_type = detect_resume_file_type(filename, content)
    raw_text = extract_raw_text(content, file_type)
    file_hash = hashlib.sha256(content).hexdigest()

    old_path = Path(resume.file_path)
    if old_path.exists():
        old_path.unlink(missing_ok=True)

    new_path = _write_isolated_resume_file(user.id, resume.id, file_type, content)
    resume.original_filename = Path(filename).name[:255]
    resume.file_path = str(new_path)
    resume.file_type = file_type
    resume.file_hash = file_hash
    resume.file_size_bytes = len(content)
    resume.raw_text = raw_text

    record_audit_log(
        db,
        user_id=user.id,
        action="resume_replaced",
        entity_type="resume",
        entity_id=resume.id,
        details={"filename": resume.original_filename, "file_type": file_type},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(resume)
    return resume


def delete_user_resume(db: Session, *, user_id: str, resume_id: str) -> None:
    """Delete a resume file from disk and database, promoting another resume if primary."""
    resume = get_user_resume_or_raise(db, user_id=user_id, resume_id=resume_id)
    was_primary = resume.is_primary
    file_path = Path(resume.file_path)
    if file_path.exists():
        file_path.unlink(missing_ok=True)

    db.delete(resume)
    db.flush()

    if was_primary:
        replacement = db.scalar(
            select(Resume)
            .where(Resume.user_id == user_id, Resume.is_active.is_(True))
            .order_by(Resume.created_at.desc())
        )
        if replacement is not None:
            replacement.is_primary = True

    record_audit_log(
        db,
        user_id=user_id,
        action="resume_deleted",
        entity_type="resume",
        entity_id=resume_id,
    )
    db.commit()
