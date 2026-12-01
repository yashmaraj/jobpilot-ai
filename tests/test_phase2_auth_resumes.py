"""Phase 2 verification tests: multi-user auth, isolation, DOCX/PDF upload, replacement, deletion."""

import io
from pathlib import Path

import pytest
from docx import Document
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.models import AuditLog, AutomationSettings, JobPreference, Resume, User
from app.services.auth_service import authenticate_user, delete_user_account, register_user
from app.services.resume_service import (
    create_resume_from_upload,
    delete_user_resume,
    get_user_resume_or_raise,
    list_user_resumes,
    replace_user_resume_file,
    update_user_resume,
)


def _make_sample_docx(text_lines: list[str]) -> bytes:
    doc = Document()
    for line in text_lines:
        doc.add_paragraph(line)
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Python"
    table.cell(0, 1).text = "FastAPI"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_sample_pdf(text: str) -> bytes:
    """Create a valid minimal single-page PDF containing uncompressed ASCII text."""
    safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({safe_text}) Tj ET".encode("ascii")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
        ),
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
        + stream
        + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_start = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(out)


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect STORAGE_DIR to a temporary directory during tests."""
    settings = get_settings()
    monkeypatch.setattr(settings, "storage_dir", tmp_path / "storage")
    settings.ensure_directories()
    return settings.storage_dir


def test_register_login_and_token_dependency(db_session: Session) -> None:
    user, token = register_user(
        db_session,
        email="Alice@Example.com",
        password="StrongPassword123",
        full_name="Alice Dev",
    )
    assert user.email == "alice@example.com"
    assert db_session.scalar(
        select(AutomationSettings).where(AutomationSettings.user_id == user.id)
    ) is not None
    pref = db_session.scalar(select(JobPreference).where(JobPreference.user_id == user.id))
    assert pref is not None and pref.search_duration_days == 7
    assert db_session.scalar(select(AuditLog).where(AuditLog.user_id == user.id)) is not None

    with pytest.raises(ValueError, match="already exists"):
        register_user(db_session, email="alice@example.com", password="StrongPassword123", full_name="Dup")

    authed_user, login_token = authenticate_user(
        db_session, email="alice@example.com", password="StrongPassword123"
    )
    assert authed_user.id == user.id
    resolved = get_current_user(token=login_token, db=db_session)
    assert resolved.id == user.id

    with pytest.raises(PermissionError):
        authenticate_user(db_session, email="alice@example.com", password="WrongPassword")

    with pytest.raises(HTTPException) as exc_info:
        get_current_user(token="invalid.jwt.token", db=db_session)
    assert exc_info.value.status_code == 401


def test_docx_and_pdf_upload_extraction_and_validation(db_session: Session) -> None:
    user, _ = register_user(
        db_session, email="bob@example.com", password="StrongPassword123", full_name="Bob ML"
    )

    docx_bytes = _make_sample_docx(["Bob ML", "Machine Learning Engineer in Chennai"])
    r_docx = create_resume_from_upload(
        db_session,
        user=user,
        filename="bob_ml.docx",
        content=docx_bytes,
        title="ML Resume",
    )
    assert r_docx.file_type == "docx"
    assert r_docx.is_primary is True  # first resume auto-primary
    assert "Machine Learning Engineer in Chennai" in (r_docx.raw_text or "")
    assert "Python | FastAPI" in (r_docx.raw_text or "")
    assert Path(r_docx.file_path).exists()

    pdf_bytes = _make_sample_pdf("Bob Python Developer Resume")
    r_pdf = create_resume_from_upload(
        db_session,
        user=user,
        filename="bob_py.pdf",
        content=pdf_bytes,
        title="Python Resume",
        is_primary=True,
    )
    assert r_pdf.file_type == "pdf"
    assert r_pdf.is_primary is True
    assert "Bob Python Developer Resume" in (r_pdf.raw_text or "")
    db_session.refresh(r_docx)
    assert r_docx.is_primary is False

    # Reject non-PDF/DOCX and spoofed headers
    with pytest.raises(ValueError, match="Only PDF and DOCX"):
        create_resume_from_upload(db_session, user=user, filename="notes.txt", content=b"hello")
    with pytest.raises(ValueError, match="valid PDF"):
        create_resume_from_upload(db_session, user=user, filename="fake.pdf", content=b"NOT_A_PDF")


def test_resume_isolation_replace_delete_and_account_cleanup(db_session: Session) -> None:
    u1, _ = register_user(db_session, email="u1@example.com", password="StrongPassword123", full_name="U1")
    u2, _ = register_user(db_session, email="u2@example.com", password="StrongPassword123", full_name="U2")

    r1 = create_resume_from_upload(
        db_session,
        user=u1,
        filename="cv1.docx",
        content=_make_sample_docx(["U1 Original Resume"]),
    )
    r2 = create_resume_from_upload(
        db_session,
        user=u1,
        filename="cv2.docx",
        content=_make_sample_docx(["U1 Secondary Resume"]),
    )

    # User 2 cannot access, update, replace, or delete User 1's resumes
    assert list_user_resumes(db_session, user_id=u2.id) == []
    with pytest.raises(LookupError):
        get_user_resume_or_raise(db_session, user_id=u2.id, resume_id=r1.id)
    with pytest.raises(LookupError):
        update_user_resume(db_session, user_id=u2.id, resume_id=r1.id, title="Hacked")
    with pytest.raises(LookupError):
        delete_user_resume(db_session, user_id=u2.id, resume_id=r1.id)

    # Replace file updates text & hash
    old_hash = r1.file_hash
    replaced = replace_user_resume_file(
        db_session,
        user=u1,
        resume_id=r1.id,
        filename="cv1_v2.pdf",
        content=_make_sample_pdf("U1 Updated PDF Resume"),
    )
    assert replaced.file_type == "pdf"
    assert replaced.file_hash != old_hash
    assert "U1 Updated PDF Resume" in (replaced.raw_text or "")

    # Deleting primary resume promotes r2 to primary
    delete_user_resume(db_session, user_id=u1.id, resume_id=r1.id)
    db_session.refresh(r2)
    assert r2.is_primary is True

    # Account deletion removes directory on disk and cascades DB records
    user_dir = Path(r2.file_path).parent
    assert user_dir.exists()
    delete_user_account(db_session, user=u1)
    assert not user_dir.exists()
    assert db_session.scalars(select(Resume).where(Resume.user_id == u1.id)).all() == []
    assert db_session.scalar(select(User).where(User.id == u1.id)) is None
