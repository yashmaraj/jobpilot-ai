"""Missing Information Assistant service: encrypted reusable Q&A and paused workflow resume."""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import ApplicationStatus, MissingInfoStatus
from app.core.security import decrypt_sensitive_value, encrypt_sensitive_value
from app.models.job import Application, ApplicationAnswer, MissingInfoRequest
from app.models.resume import CandidateAnswer
from app.models.user import User
from app.services.auth_service import record_audit_log
from app.services.duplicate_service import record_activity
from app.services.profile_service import get_or_create_automation_settings


def get_saved_answers_map(db: Session, *, user_id: str) -> dict[str, str]:
    """Return decrypted verified answers keyed by normalized question_key for a user."""
    rows = db.scalars(
        select(CandidateAnswer).where(CandidateAnswer.user_id == user_id)
    ).all()
    answers: dict[str, str] = {}
    for row in rows:
        try:
            answers[row.question_key] = decrypt_sensitive_value(row.answer_encrypted)
        except ValueError:
            continue
    return answers


def list_saved_answers(db: Session, *, user_id: str) -> list[dict]:
    rows = db.scalars(
        select(CandidateAnswer)
        .where(CandidateAnswer.user_id == user_id)
        .order_by(CandidateAnswer.updated_at.desc())
    ).all()
    items: list[dict] = []
    for row in rows:
        try:
            val = decrypt_sensitive_value(row.answer_encrypted)
        except ValueError:
            val = "[unable to decrypt]"
        items.append(
            {
                "id": row.id,
                "question_key": row.question_key,
                "question_text": row.question_text,
                "answer_value": val,
                "is_sensitive": row.is_sensitive,
                "user_confirmed_save": row.user_confirmed_save,
                "updated_at": row.updated_at,
            }
        )
    return items


def delete_saved_answer(db: Session, *, user_id: str, answer_id: str) -> None:
    row = db.scalar(
        select(CandidateAnswer).where(
            CandidateAnswer.id == answer_id,
            CandidateAnswer.user_id == user_id,
        )
    )
    if row is None:
        raise LookupError("Saved candidate answer not found.")
    db.delete(row)
    db.commit()


def create_missing_info_requests(
    db: Session,
    *,
    user_id: str,
    application: Application,
    questions: list[dict],
) -> list[MissingInfoRequest]:
    """Queue unanswered application questions without duplicating existing pending prompts."""
    existing = {
        r.field_key: r
        for r in db.scalars(
            select(MissingInfoRequest).where(
                MissingInfoRequest.user_id == user_id,
                MissingInfoRequest.application_id == application.id,
                MissingInfoRequest.status == MissingInfoStatus.PENDING.value,
            )
        ).all()
    }
    created: list[MissingInfoRequest] = []
    for q in questions:
        if q["field_key"] in existing:
            continue
        req = MissingInfoRequest(
            user_id=user_id,
            application_id=application.id,
            field_key=q["field_key"],
            question_text=q["question_text"],
            field_type=q.get("field_type", "text"),
            options_json=q.get("options") or [],
            reason_needed=q["reason_needed"],
            is_sensitive=bool(q.get("is_sensitive", True)),
            status=MissingInfoStatus.PENDING.value,
        )
        db.add(req)
        created.append(req)

    application.status = ApplicationStatus.MISSING_INFORMATION.value
    db.flush()
    return created


def list_missing_info_requests(
    db: Session,
    *,
    user_id: str,
    status: str | None = MissingInfoStatus.PENDING.value,
) -> list[tuple[MissingInfoRequest, Application]]:
    stmt = (
        select(MissingInfoRequest, Application)
        .join(Application, MissingInfoRequest.application_id == Application.id)
        .where(MissingInfoRequest.user_id == user_id)
    )
    if status:
        stmt = stmt.where(MissingInfoRequest.status == status)
    stmt = stmt.order_by(MissingInfoRequest.created_at.asc())
    return list(db.execute(stmt).all())


def answer_missing_info_request(
    db: Session,
    *,
    user: User,
    request_id: str,
    answer_text: str,
    save_to_profile: bool = True,
) -> tuple[MissingInfoRequest, Application]:
    """Save verified user answer (encrypted), optionally persist to profile, and resume app."""
    cleaned = (answer_text or "").strip()
    if not cleaned:
        raise ValueError("Answer cannot be empty.")

    req = db.scalar(
        select(MissingInfoRequest).where(
            MissingInfoRequest.id == request_id,
            MissingInfoRequest.user_id == user.id,
        )
    )
    if req is None:
        raise LookupError("Missing information request not found.")

    encrypted = encrypt_sensitive_value(cleaned)
    now = datetime.now(timezone.utc)
    req.provided_answer_encrypted = encrypted
    req.save_to_profile = save_to_profile
    req.status = MissingInfoStatus.ANSWERED.value
    req.resolved_at = now

    db.add(
        ApplicationAnswer(
            user_id=user.id,
            application_id=req.application_id,
            question_key=req.field_key,
            question=req.question_text,
            answer_encrypted=encrypted,
        )
    )

    if save_to_profile:
        existing_ans = db.scalar(
            select(CandidateAnswer).where(
                CandidateAnswer.user_id == user.id,
                CandidateAnswer.question_key == req.field_key,
            )
        )
        if existing_ans is None:
            existing_ans = CandidateAnswer(
                user_id=user.id,
                question_key=req.field_key,
                question_text=req.question_text,
                answer_encrypted=encrypted,
                is_sensitive=req.is_sensitive,
                user_confirmed_save=True,
                source="explicit_confirmation",
            )
            db.add(existing_ans)
        else:
            existing_ans.answer_encrypted = encrypted
            existing_ans.user_confirmed_save = True

        # Reuse verified answer for any other pending applications asking the exact same key
        sibling_reqs = db.scalars(
            select(MissingInfoRequest).where(
                MissingInfoRequest.user_id == user.id,
                MissingInfoRequest.field_key == req.field_key,
                MissingInfoRequest.status == MissingInfoStatus.PENDING.value,
                MissingInfoRequest.id != req.id,
            )
        ).all()
        for sib in sibling_reqs:
            sib.provided_answer_encrypted = encrypted
            sib.save_to_profile = True
            sib.status = MissingInfoStatus.ANSWERED.value
            sib.resolved_at = now

    db.flush()

    # Check if all missing questions for affected application(s) are now resolved
    affected_app_ids = {req.application_id}
    if save_to_profile:
        all_user_apps = db.scalars(
            select(Application).where(
                Application.user_id == user.id,
                Application.status == ApplicationStatus.MISSING_INFORMATION.value,
            )
        ).all()
        affected_app_ids.update(a.id for a in all_user_apps)

    settings_row = get_or_create_automation_settings(db, user_id=user.id)
    for app_id in affected_app_ids:
        app_row = db.scalar(
            select(Application).where(Application.id == app_id, Application.user_id == user.id)
        )
        if app_row is None:
            continue
        remaining_pending = db.scalars(
            select(MissingInfoRequest.id).where(
                MissingInfoRequest.application_id == app_id,
                MissingInfoRequest.status == MissingInfoStatus.PENDING.value,
            )
        ).all()
        if not remaining_pending:
            app_row.status = (
                ApplicationStatus.AWAITING_USER_APPROVAL.value
                if settings_row.require_approval_before_submit
                else ApplicationStatus.READY_TO_APPLY.value
            )

    record_audit_log(
        db,
        user_id=user.id,
        action="missing_info_answered",
        entity_type="missing_info_request",
        entity_id=req.id,
        details={"field_key": req.field_key, "saved_to_profile": save_to_profile},
    )
    record_activity(
        db,
        user_id=user.id,
        activity_type="missing_info_answered",
        description=f"Provided answer for '{req.question_text}' ({'saved for reuse' if save_to_profile else 'one-time'}).",
    )
    db.commit()
    db.refresh(req)
    app_row = db.scalar(select(Application).where(Application.id == req.application_id))
    assert app_row is not None
    return req, app_row
