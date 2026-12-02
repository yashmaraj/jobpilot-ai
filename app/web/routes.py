"""Python-served SaaS web UI routes (8-section unified navigation + centralized DB)."""

import json
from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE_NAME, get_optional_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.enums import (
    ApplicationStatus,
    MissingInfoStatus,
    TRACKER_DISPLAY_STATUSES,
    to_tracker_status,
)
from app.models.portal import PortalConfig
from app.models.user import User
from app.services.application_service import (
    approve_and_submit_application,
    control_auto_apply_batch,
    get_auto_apply_queue_summary,
    retry_failed_applications,
    run_full_ai_workflow,
    start_sequential_auto_apply_batch,
    update_application_status,
)
from app.services.auth_service import authenticate_user, delete_user_account, register_user
from app.services.backup_service import (
    export_user_backup_bundle,
    get_or_create_user_settings,
    restore_user_backup_bundle,
    update_user_settings,
)
from app.services.dashboard_service import get_dashboard_overview, list_application_history
from app.services.matching_service import run_job_matching_for_user
from app.services.missing_info_service import (
    answer_missing_info_request,
    delete_saved_answer,
    list_missing_info_requests,
    list_saved_answers,
)
from app.services.preference_service import (
    add_single_user_role,
    add_user_location,
    delete_user_location,
    delete_user_role,
    get_ai_role_suggestions_for_user,
    get_or_create_job_preference,
    list_user_locations,
    list_user_roles,
    set_search_duration,
    update_extended_preferences,
)
from app.services.profile_service import (
    get_or_create_automation_settings,
    list_user_profiles,
    parse_resume_to_profile,
    update_automation_settings,
    update_user_profile,
)
from app.services.resume_service import (
    create_resume_from_upload,
    delete_user_resume,
    list_user_resumes,
    update_user_resume,
)
from app.services.search_service import (
    add_company_career_source,
    delete_company_career_source,
    execute_job_search,
    import_direct_job_url,
    list_company_sources_for_user,
    list_unified_jobs_for_user,
    list_user_search_runs,
    set_jobs_selection,
)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter(include_in_schema=False)


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


@router.get("/", response_class=HTMLResponse)
def home(current_user: User | None = Depends(get_optional_user)) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    return RedirectResponse(url="/dashboard", status_code=303)


@router.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    current_user: User | None = Depends(get_optional_user),
) -> Response:
    if current_user is not None:
        return RedirectResponse(url="/dashboard", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"current_user": None, "error": None})


@router.post("/login")
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
) -> Response:
    ip = request.client.host if request.client else None
    try:
        _user, token = authenticate_user(db, email=email, password=password, ip_address=ip)
    except PermissionError as exc:
        return templates.TemplateResponse(
            request,
            "login.html",
            {"current_user": None, "error": str(exc)},
            status_code=401,
        )
    resp = RedirectResponse(url="/dashboard", status_code=303)
    resp.set_cookie(key=SESSION_COOKIE_NAME, value=token, httponly=True, samesite="lax")
    return resp


@router.get("/register", response_class=HTMLResponse)
def register_page(
    request: Request,
    current_user: User | None = Depends(get_optional_user),
) -> Response:
    if current_user is not None:
        return RedirectResponse(url="/dashboard", status_code=303)
    return templates.TemplateResponse(request, "register.html", {"current_user": None, "error": None})


@router.post("/register")
def register_submit(
    request: Request,
    full_name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
) -> Response:
    ip = request.client.host if request.client else None
    try:
        _user, token = register_user(
            db, email=email, password=password, full_name=full_name, ip_address=ip
        )
    except ValueError as exc:
        return templates.TemplateResponse(
            request,
            "register.html",
            {"current_user": None, "error": str(exc)},
            status_code=400,
        )
    resp = RedirectResponse(url="/resumes", status_code=303)
    resp.set_cookie(key=SESSION_COOKIE_NAME, value=token, httponly=True, samesite="lax")
    return resp


@router.post("/logout")
def logout_submit() -> RedirectResponse:
    resp = RedirectResponse(url="/login", status_code=303)
    resp.delete_cookie(key=SESSION_COOKIE_NAME)
    return resp


# 1. Dashboard
@router.get("/dashboard", response_class=HTMLResponse)
def dashboard_page(
    request: Request,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    overview = get_dashboard_overview(db, user_id=current_user.id)
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "current_user": current_user,
            "active_page": "dashboard",
            "overview": overview,
            "message": message,
            "error": error,
        },
    )


@router.post("/workflow/start")
def workflow_start_submit(
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        res = run_full_ai_workflow(db, user=current_user)
        msg = (
            f"Workflow finished: {res['discovered']} discovered, {res['matched']} matched, "
            f"{res['submitted']} submitted, {res['missing_information']} need input, "
            f"{res['awaiting_approval']} awaiting approval."
        )
        return RedirectResponse(url=f"/dashboard?message={quote_plus(msg)}", status_code=303)
    except (ValueError, LookupError) as exc:
        return RedirectResponse(url=f"/dashboard?error={quote_plus(str(exc))}", status_code=303)


# 2. Resume Upload
@router.get("/resumes", response_class=HTMLResponse)
def resumes_page(
    request: Request,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    resumes = list_user_resumes(db, user_id=current_user.id)
    return templates.TemplateResponse(
        request,
        "resumes.html",
        {
            "current_user": current_user,
            "active_page": "resumes",
            "resumes": resumes,
            "message": message,
            "error": error,
        },
    )


@router.post("/resumes/upload")
async def resumes_upload_submit(
    request: Request,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    is_primary: str | None = Form(default=None),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    content = await file.read()
    ip = request.client.host if request.client else None
    try:
        resume = create_resume_from_upload(
            db,
            user=current_user,
            filename=file.filename or "resume.pdf",
            content=content,
            title=title or None,
            is_primary=(is_primary == "true"),
            ip_address=ip,
        )
        try:
            parse_resume_to_profile(db, user=current_user, resume_id=resume.id)
            msg = "Resume uploaded and AI candidate profile synced."
        except ValueError:
            msg = "Resume uploaded (no extractable text found for parsing)."
        return RedirectResponse(url=f"/resumes?message={quote_plus(msg)}", status_code=303)
    except ValueError as exc:
        return RedirectResponse(url=f"/resumes?error={quote_plus(str(exc))}", status_code=303)


@router.post("/resumes/{resume_id}/primary")
def resumes_set_primary_submit(
    resume_id: str,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        update_user_resume(db, user_id=current_user.id, resume_id=resume_id, is_primary=True)
        return RedirectResponse(url="/resumes?message=Active+resume+updated.", status_code=303)
    except LookupError as exc:
        return RedirectResponse(url=f"/resumes?error={quote_plus(str(exc))}", status_code=303)


@router.post("/resumes/{resume_id}/delete")
def resumes_delete_submit(
    resume_id: str,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        delete_user_resume(db, user_id=current_user.id, resume_id=resume_id)
        return RedirectResponse(url="/resumes?message=Resume+deleted.", status_code=303)
    except LookupError as exc:
        return RedirectResponse(url=f"/resumes?error={quote_plus(str(exc))}", status_code=303)


# 3. Candidate Profile
@router.get("/profile", response_class=HTMLResponse)
def profile_page(
    request: Request,
    resume_id: str | None = None,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    resumes = list_user_resumes(db, user_id=current_user.id)
    profiles = list_user_profiles(db, user_id=current_user.id)
    selected_resume = (
        next((r for r in resumes if r.id == resume_id), None)
        or next((r for r in resumes if r.is_primary), None)
        or (resumes[0] if resumes else None)
    )
    selected_profile = None
    if selected_resume:
        selected_profile = next((p for p in profiles if p.resume_id == selected_resume.id), None)
    if selected_profile is None and profiles:
        selected_profile = profiles[0]
    return templates.TemplateResponse(
        request,
        "profile.html",
        {
            "current_user": current_user,
            "active_page": "profile",
            "resumes": resumes,
            "selected_resume": selected_resume,
            "profile": selected_profile,
            "message": message,
            "error": error,
        },
    )


@router.post("/profile/parse")
def profile_parse_submit(
    resume_id: str = Form(...),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        _profile, mode = parse_resume_to_profile(db, user=current_user, resume_id=resume_id)
        return RedirectResponse(
            url=f"/profile?resume_id={resume_id}&message={quote_plus(f'Profile synced ({mode}).')}",
            status_code=303,
        )
    except (LookupError, ValueError) as exc:
        return RedirectResponse(
            url=f"/profile?resume_id={resume_id}&error={quote_plus(str(exc))}",
            status_code=303,
        )


@router.post("/profile/{profile_id}/update")
def profile_update_submit(
    profile_id: str,
    full_name: str | None = Form(default=None),
    email: str | None = Form(default=None),
    phone: str | None = Form(default=None),
    location: str | None = Form(default=None),
    current_job_title: str | None = Form(default=None),
    college: str | None = Form(default=None),
    graduation_year: str | None = Form(default=None),
    summary: str | None = Form(default=None),
    total_experience_years: float = Form(default=0.0),
    skills_csv: str = Form(default=""),
    programming_languages_csv: str = Form(default=""),
    frameworks_csv: str = Form(default=""),
    tools_csv: str = Form(default=""),
    spoken_languages_csv: str = Form(default=""),
    certifications_csv: str = Form(default=""),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        profile = update_user_profile(
            db,
            user_id=current_user.id,
            profile_id=profile_id,
            updates={
                "full_name": (full_name or "").strip() or None,
                "email": (email or "").strip() or None,
                "phone": (phone or "").strip() or None,
                "location": (location or "").strip() or None,
                "current_job_title": (current_job_title or "").strip() or None,
                "college": (college or "").strip() or None,
                "graduation_year": (graduation_year or "").strip() or None,
                "summary": (summary or "").strip() or None,
                "total_experience_years": total_experience_years,
                "skills": _split_csv(skills_csv),
                "programming_languages": _split_csv(programming_languages_csv),
                "frameworks": _split_csv(frameworks_csv),
                "tools": _split_csv(tools_csv),
                "spoken_languages": _split_csv(spoken_languages_csv),
                "certifications": _split_csv(certifications_csv),
            },
        )
        return RedirectResponse(
            url=f"/profile?resume_id={profile.resume_id}&message={quote_plus('Candidate profile saved to database.')}",
            status_code=303,
        )
    except LookupError as exc:
        return RedirectResponse(url=f"/profile?error={quote_plus(str(exc))}", status_code=303)


# 4. Job Preferences
@router.get("/preferences", response_class=HTMLResponse)
def preferences_page(
    request: Request,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    pref = get_or_create_job_preference(db, user_id=current_user.id)
    locations = list_user_locations(db, user_id=current_user.id)
    roles = list_user_roles(db, user_id=current_user.id)
    suggestions = get_ai_role_suggestions_for_user(db, user_id=current_user.id)
    return templates.TemplateResponse(
        request,
        "preferences.html",
        {
            "current_user": current_user,
            "active_page": "preferences",
            "pref": pref,
            "locations": locations,
            "roles": roles,
            "ai_suggested_roles": suggestions,
            "message": message,
            "error": error,
        },
    )


@router.post("/preferences/locations/add")
def preferences_add_location(
    city_or_region: str = Form(...),
    country: str | None = Form(default=None),
    work_modes: list[str] = Form(default=[]),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        add_user_location(
            db,
            user_id=current_user.id,
            city_or_region=city_or_region,
            country=country,
            work_modes=work_modes,
        )
        return RedirectResponse(url="/preferences?message=Location+added.", status_code=303)
    except ValueError as exc:
        return RedirectResponse(url=f"/preferences?error={quote_plus(str(exc))}", status_code=303)


@router.post("/preferences/locations/{location_id}/delete")
def preferences_delete_location(
    location_id: str,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        delete_user_location(db, user_id=current_user.id, location_id=location_id)
        return RedirectResponse(url="/preferences?message=Location+removed.", status_code=303)
    except LookupError as exc:
        return RedirectResponse(url=f"/preferences?error={quote_plus(str(exc))}", status_code=303)


@router.post("/preferences/roles/add")
def preferences_add_role(
    role_title: str = Form(...),
    is_ai_suggested: str = Form(default="false"),
    priority_rank: int | None = Form(default=None),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        add_single_user_role(
            db,
            user_id=current_user.id,
            role_title=role_title,
            is_ai_suggested=(is_ai_suggested == "true"),
            priority_rank=priority_rank,
        )
        return RedirectResponse(url="/preferences?message=Job+role+added.", status_code=303)
    except ValueError as exc:
        return RedirectResponse(url=f"/preferences?error={quote_plus(str(exc))}", status_code=303)


@router.post("/preferences/roles/{role_id}/delete")
def preferences_delete_role(
    role_id: str,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        delete_user_role(db, user_id=current_user.id, role_id=role_id)
        return RedirectResponse(url="/preferences?message=Role+removed.", status_code=303)
    except LookupError as exc:
        return RedirectResponse(url=f"/preferences?error={quote_plus(str(exc))}", status_code=303)


@router.post("/preferences/duration")
def preferences_update_duration(
    search_duration_days: int = Form(...),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        set_search_duration(db, user_id=current_user.id, search_duration_days=search_duration_days)
        return RedirectResponse(url="/preferences?message=Search+duration+updated.", status_code=303)
    except ValueError as exc:
        return RedirectResponse(url=f"/preferences?error={quote_plus(str(exc))}", status_code=303)


@router.post("/preferences/extended")
def preferences_update_extended(
    experience_level: str = Form(default="Fresher / Entry-Level"),
    salary_expectation: str = Form(default=""),
    search_duration_days: int = Form(default=7),
    employment_types: list[str] = Form(default=["Full-time"]),
    preferred_work_modes: list[str] = Form(default=["remote", "hybrid", "onsite"]),
    preferred_skills_csv: str = Form(default=""),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        set_search_duration(db, user_id=current_user.id, search_duration_days=search_duration_days)
        update_extended_preferences(
            db,
            user_id=current_user.id,
            experience_level=experience_level,
            preferred_work_modes=preferred_work_modes,
            employment_types=employment_types,
            salary_expectation=salary_expectation,
            preferred_skills=_split_csv(preferred_skills_csv),
        )
        return RedirectResponse(
            url="/preferences?message=Preferences+saved.+Job+Search+is+enabled.",
            status_code=303,
        )
    except ValueError as exc:
        return RedirectResponse(url=f"/preferences?error={quote_plus(str(exc))}", status_code=303)


# 5. Job Search (Unified Primary 6 + Secondary + AI Match Scores + Selection)
@router.get("/search", response_class=HTMLResponse)
def search_page(
    request: Request,
    q: str | None = None,
    source_tier: str | None = None,
    work_mode: str | None = None,
    sort_by: str = "priority",
    hide_already_applied: str | None = None,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    company_sources = list_company_sources_for_user(db, user_id=current_user.id)
    runs = list_user_search_runs(db, user_id=current_user.id, limit=1)
    rows = list_unified_jobs_for_user(
        db,
        user_id=current_user.id,
        q=q,
        source_tier=source_tier or None,
        work_mode=work_mode or None,
        hide_already_applied=(hide_already_applied == "true"),
        sort_by=sort_by,
    )
    return templates.TemplateResponse(
        request,
        "search.html",
        {
            "current_user": current_user,
            "active_page": "search",
            "company_sources": company_sources,
            "latest_run": runs[0] if runs else None,
            "rows": rows,
            "filters": {
                "q": q,
                "source_tier": source_tier,
                "work_mode": work_mode,
                "sort_by": sort_by,
                "hide_already_applied": (hide_already_applied == "true"),
            },
            "message": message,
            "error": error,
        },
    )


@router.post("/search/run")
def search_run_submit(
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        run = execute_job_search(db, user=current_user)
        try:
            run_job_matching_for_user(db, user=current_user)
        except ValueError:
            pass
        msg = f"Search completed (Primary 1-6 + Secondary): {run.total_discovered} new active vacancies ({run.total_duplicates_skipped} duplicates skipped)."
        return RedirectResponse(url=f"/search?message={quote_plus(msg)}", status_code=303)
    except ValueError as exc:
        return RedirectResponse(url=f"/search?error={quote_plus(str(exc))}", status_code=303)


@router.post("/search/import-url")
def search_import_url_submit(
    job_url: str = Form(...),
    company_name: str = Form(...),
    job_title: str = Form(...),
    portal_key: str = Form(default="company_career_page"),
    location: str = Form(default="Not Available"),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        import_direct_job_url(
            db,
            user=current_user,
            job_url=job_url,
            portal_key=portal_key,
            company_name=company_name,
            job_title=job_title,
            location=location,
        )
        try:
            run_job_matching_for_user(db, user=current_user)
        except ValueError:
            pass
        return RedirectResponse(url="/search?message=Posting+imported+and+scored.", status_code=303)
    except ValueError as exc:
        return RedirectResponse(url=f"/search?error={quote_plus(str(exc))}", status_code=303)


@router.post("/search/select-to-apply")
def search_select_to_apply_submit(
    job_ids: list[str] = Form(default=[]),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    # Clear old selection for unchecked jobs? Only set checked jobs and redirect to Auto Apply!
    all_jobs = list_unified_jobs_for_user(db, user_id=current_user.id)
    all_ids = [r["job"].id for r in all_jobs]
    if all_ids:
        set_jobs_selection(db, user_id=current_user.id, job_ids=all_ids, selected=False)
    count = set_jobs_selection(db, user_id=current_user.id, job_ids=job_ids, selected=True)
    return RedirectResponse(
        url=f"/auto-apply?message={quote_plus(f'{count} eligible job(s) queued for Auto Apply.')}",
        status_code=303,
    )


@router.post("/search/companies/add")
def search_add_company_submit(
    company_name: str = Form(...),
    ats_type: str = Form(...),
    career_url: str = Form(...),
    board_token: str | None = Form(default=None),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        add_company_career_source(
            db,
            user_id=current_user.id,
            company_name=company_name,
            ats_type=ats_type,
            career_url=career_url,
            board_token=board_token,
        )
        return RedirectResponse(url="/search?message=Company+source+added.", status_code=303)
    except ValueError as exc:
        return RedirectResponse(url=f"/search?error={quote_plus(str(exc))}", status_code=303)


@router.post("/search/companies/{source_id}/delete")
def search_delete_company_submit(
    source_id: str,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        delete_company_career_source(db, user_id=current_user.id, source_id=source_id)
        return RedirectResponse(url="/search?message=Company+source+removed.", status_code=303)
    except LookupError as exc:
        return RedirectResponse(url=f"/search?error={quote_plus(str(exc))}", status_code=303)


# Redirect legacy /matches to integrated /search
@router.get("/matches", response_class=HTMLResponse)
def legacy_matches_redirect() -> RedirectResponse:
    return RedirectResponse(url="/search?sort_by=score", status_code=302)


# 6. Auto Apply (Sequential + Live Progress + Pause/Resume/Stop + Missing Info)
@router.get("/auto-apply", response_class=HTMLResponse)
def auto_apply_page(
    request: Request,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    queue = get_auto_apply_queue_summary(db, user_id=current_user.id)
    pending_requests = list_missing_info_requests(
        db, user_id=current_user.id, status=MissingInfoStatus.PENDING.value
    )
    return templates.TemplateResponse(
        request,
        "auto_apply.html",
        {
            "current_user": current_user,
            "active_page": "auto_apply",
            "queue": queue,
            "pending_requests": pending_requests,
            "message": message,
            "error": error,
        },
    )


@router.post("/auto-apply/start")
def auto_apply_start_submit(
    job_ids: list[str] = Form(default=[]),
    authorized_by_user: str | None = Form(default=None),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        batch = start_sequential_auto_apply_batch(
            db,
            user=current_user,
            job_ids=job_ids,
            authorized_by_user=(authorized_by_user == "true"),
            background=True,
        )
        return RedirectResponse(
            url=f"/auto-apply?message={quote_plus(f'Sequential Auto Apply started ({batch.total_selected} jobs).')}",
            status_code=303,
        )
    except ValueError as exc:
        return RedirectResponse(url=f"/auto-apply?error={quote_plus(str(exc))}", status_code=303)


@router.post("/auto-apply/batches/{batch_id}/{action}")
def auto_apply_batch_control_submit(
    batch_id: str,
    action: str,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        batch = control_auto_apply_batch(db, user=current_user, batch_id=batch_id, action=action)
        return RedirectResponse(
            url=f"/auto-apply?message={quote_plus(f'Batch status: {batch.status}.')}",
            status_code=303,
        )
    except (ValueError, LookupError) as exc:
        return RedirectResponse(url=f"/auto-apply?error={quote_plus(str(exc))}", status_code=303)


@router.post("/auto-apply/retry-failed")
def auto_apply_retry_failed_submit(
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        batch = retry_failed_applications(db, user=current_user, background=True)
        return RedirectResponse(
            url=f"/auto-apply?message={quote_plus(f'Retrying {batch.total_selected} failed application(s).')}",
            status_code=303,
        )
    except ValueError as exc:
        return RedirectResponse(url=f"/auto-apply?error={quote_plus(str(exc))}", status_code=303)


@router.get("/missing-info", response_class=HTMLResponse)
def legacy_missing_info_redirect() -> RedirectResponse:
    return RedirectResponse(url="/auto-apply", status_code=302)


@router.post("/missing-info/{request_id}/answer")
def missing_info_answer_submit(
    request_id: str,
    answer: str = Form(...),
    save_to_profile: str | None = Form(default=None),
    redirect_to: str = Form(default="/auto-apply"),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    target = redirect_to if redirect_to.startswith("/") else "/auto-apply"
    try:
        _req, app_row = answer_missing_info_request(
            db,
            user=current_user,
            request_id=request_id,
            answer_text=answer,
            save_to_profile=(save_to_profile == "true"),
        )
        msg = f"Answer saved. Application updated to '{app_row.status}'."
        return RedirectResponse(url=f"{target}?message={quote_plus(msg)}", status_code=303)
    except (ValueError, LookupError) as exc:
        return RedirectResponse(url=f"{target}?error={quote_plus(str(exc))}", status_code=303)


@router.post("/missing-info/answers/{answer_id}/delete")
def missing_info_delete_saved_answer(
    answer_id: str,
    redirect_to: str = Form(default="/settings"),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    target = redirect_to if redirect_to.startswith("/") else "/settings"
    try:
        delete_saved_answer(db, user_id=current_user.id, answer_id=answer_id)
        return RedirectResponse(url=f"{target}?message=Saved+answer+deleted.", status_code=303)
    except LookupError as exc:
        return RedirectResponse(url=f"{target}?error={quote_plus(str(exc))}", status_code=303)


# 7. Application Tracker
@router.get("/tracker", response_class=HTMLResponse)
def tracker_page(
    request: Request,
    company: str | None = None,
    role: str | None = None,
    location: str | None = None,
    status: str | None = None,
    sort_dir: str = "desc",
    only_already_applied: str | None = None,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    raw_rows = list_application_history(
        db,
        user_id=current_user.id,
        company=company or None,
        role=role or None,
        location=location or None,
        status=status or None,
        only_already_applied=(only_already_applied == "true"),
        sort_dir=sort_dir,
    )
    rows = [(app, r_title, to_tracker_status(app.status)) for app, r_title in raw_rows]
    return templates.TemplateResponse(
        request,
        "tracker.html",
        {
            "current_user": current_user,
            "active_page": "tracker",
            "applications": rows,
            "tracker_statuses": TRACKER_DISPLAY_STATUSES,
            "filters": {
                "company": company,
                "role": role,
                "location": location,
                "status": status,
                "sort_dir": sort_dir,
                "only_already_applied": (only_already_applied == "true"),
            },
            "message": message,
            "error": error,
        },
    )


@router.post("/tracker/{application_id}/status")
def tracker_update_status_submit(
    application_id: str,
    status: str = Form(...),
    confirmation_reference: str = Form(default=""),
    notes: str = Form(default=""),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        enum_status = ApplicationStatus(status)
        update_application_status(
            db,
            user=current_user,
            application_id=application_id,
            new_status=enum_status,
            confirmation_reference=confirmation_reference or None,
            notes=notes,
        )
        return RedirectResponse(url="/tracker?message=Application+tracker+updated.", status_code=303)
    except (ValueError, LookupError) as exc:
        return RedirectResponse(url=f"/tracker?error={quote_plus(str(exc))}", status_code=303)


@router.post("/applications/{application_id}/approve")
def approve_application_submit(
    application_id: str,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        app_row = approve_and_submit_application(
            db, user=current_user, application_id=application_id
        )
        return RedirectResponse(
            url=f"/tracker?message={quote_plus(f'Application updated: {app_row.status}')}",
            status_code=303,
        )
    except LookupError as exc:
        return RedirectResponse(url=f"/tracker?error={quote_plus(str(exc))}", status_code=303)


# 8. Settings & Backup/Restore
@router.get("/settings", response_class=HTMLResponse)
def settings_page(
    request: Request,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    row = get_or_create_automation_settings(db, user_id=current_user.id)
    user_settings = get_or_create_user_settings(db, user_id=current_user.id)
    saved_answers = list_saved_answers(db, user_id=current_user.id)
    app_settings = get_settings()
    return templates.TemplateResponse(
        request,
        "settings.html",
        {
            "current_user": current_user,
            "active_page": "settings",
            "settings_row": row,
            "user_settings": user_settings,
            "saved_answers": saved_answers,
            "has_gemini_key": bool(row.gemini_api_key_encrypted or app_settings.gemini_api_key),
            "message": message,
            "error": error,
        },
    )


@router.post("/settings")
def settings_submit(
    llm_provider: str = Form(...),
    ollama_base_url: str = Form(default="http://localhost:11434"),
    ollama_model: str = Form(default="llama3.1:8b"),
    gemini_model: str = Form(default="gemini-2.5-pro"),
    gemini_api_key: str = Form(default=""),
    min_match_score_to_apply: int = Form(default=65),
    max_applications_per_day: int = Form(default=15),
    require_approval_before_submit: str | None = Form(default=None),
    auto_submit_enabled: str | None = Form(default=None),
    in_app_alerts: str | None = Form(default=None),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    kwargs = {
        "llm_provider": llm_provider,
        "ollama_base_url": ollama_base_url,
        "ollama_model": ollama_model,
        "gemini_model": gemini_model,
        "min_match_score_to_apply": min_match_score_to_apply,
        "max_applications_per_day": max_applications_per_day,
        "require_approval_before_submit": require_approval_before_submit == "true",
        "auto_submit_enabled": auto_submit_enabled == "true",
    }
    if gemini_api_key.strip():
        kwargs["gemini_api_key"] = gemini_api_key.strip()
    update_automation_settings(db, user=current_user, **kwargs)
    update_user_settings(
        db,
        user=current_user,
        notification_preferences={"in_app_alerts": in_app_alerts == "true"},
    )
    return RedirectResponse(url="/settings?message=Settings+saved.", status_code=303)


@router.get("/settings/backup/download")
def download_backup_json(
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    bundle = export_user_backup_bundle(db, user=current_user)
    return JSONResponse(
        content=bundle,
        headers={"Content-Disposition": "attachment; filename=jobpilot-backup.json"},
    )


@router.post("/settings/backup/restore")
async def restore_backup_json(
    backup_file: UploadFile = File(...),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        raw = await backup_file.read()
        bundle = json.loads(raw.decode("utf-8"))
        counts = restore_user_backup_bundle(db, user=current_user, bundle=bundle)
        msg = f"Restored {counts['locations']} locations, {counts['roles']} roles, {counts['company_sources']} company sources."
        return RedirectResponse(url=f"/settings?message={quote_plus(msg)}", status_code=303)
    except Exception as exc:
        return RedirectResponse(url=f"/settings?error={quote_plus(str(exc))}", status_code=303)


@router.post("/account/delete")
def account_delete_submit(
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    delete_user_account(db, user=current_user)
    resp = RedirectResponse(url="/register", status_code=303)
    resp.delete_cookie(key=SESSION_COOKIE_NAME)
    return resp
