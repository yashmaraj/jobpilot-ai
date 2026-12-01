"""Python-served SaaS web UI routes (Jinja2 + cookie session auth)."""

from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE_NAME, get_optional_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.enums import ApplicationStatus, MatchCategory, MissingInfoStatus
from app.models.portal import PortalConfig
from app.models.user import User
from sqlalchemy import select
from app.services.application_service import (
    approve_and_submit_application,
    run_full_ai_workflow,
)
from app.services.auth_service import authenticate_user, delete_user_account, register_user
from app.services.dashboard_service import get_dashboard_overview, list_application_history
from app.services.matching_service import list_user_matches, run_job_matching_for_user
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
    list_company_sources_for_user,
    list_user_discovered_jobs,
    list_user_search_runs,
)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter(include_in_schema=False)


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
        return RedirectResponse(url="/resumes", status_code=303)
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
    resp = RedirectResponse(url="/resumes", status_code=303)
    resp.set_cookie(key=SESSION_COOKIE_NAME, value=token, httponly=True, samesite="lax")
    return resp


@router.get("/register", response_class=HTMLResponse)
def register_page(
    request: Request,
    current_user: User | None = Depends(get_optional_user),
) -> Response:
    if current_user is not None:
        return RedirectResponse(url="/resumes", status_code=303)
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
            msg = "Resume uploaded and candidate profile parsed."
        except ValueError:
            msg = "Resume uploaded (no extractable text found for parsing)."
        return RedirectResponse(
            url=f"/resumes?message={quote_plus(msg)}",
            status_code=303,
        )
    except ValueError as exc:
        return RedirectResponse(
            url=f"/resumes?error={quote_plus(str(exc))}",
            status_code=303,
        )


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
        return RedirectResponse(url="/resumes?message=Primary+resume+updated.", status_code=303)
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
    selected_resume = next((r for r in resumes if r.id == resume_id), None) or (resumes[0] if resumes else None)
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
            url=f"/profile?resume_id={resume_id}&message={quote_plus(f'Profile parsed ({mode}).')}",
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
    headline: str | None = Form(default=None),
    summary: str | None = Form(default=None),
    total_experience_years: float = Form(default=0.0),
    skills_csv: str = Form(default=""),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    skills = [s.strip() for s in skills_csv.split(",") if s.strip()]
    try:
        profile = update_user_profile(
            db,
            user_id=current_user.id,
            profile_id=profile_id,
            updates={
                "full_name": full_name,
                "email": email,
                "phone": phone,
                "location": location,
                "headline": headline,
                "summary": summary,
                "total_experience_years": total_experience_years,
                "skills": skills,
            },
        )
        return RedirectResponse(
            url=f"/profile?resume_id={profile.resume_id}&message={quote_plus('Candidate profile saved.')}",
            status_code=303,
        )
    except LookupError as exc:
        return RedirectResponse(url=f"/profile?error={quote_plus(str(exc))}", status_code=303)


@router.get("/settings", response_class=HTMLResponse)
def settings_page(
    request: Request,
    message: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    row = get_or_create_automation_settings(db, user_id=current_user.id)
    app_settings = get_settings()
    return templates.TemplateResponse(
        request,
        "settings.html",
        {
            "current_user": current_user,
            "active_page": "settings",
            "settings_row": row,
            "has_gemini_key": bool(row.gemini_api_key_encrypted or app_settings.gemini_api_key),
            "message": message,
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
    return RedirectResponse(url="/settings?message=Settings+saved.", status_code=303)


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


@router.get("/search", response_class=HTMLResponse)
def search_page(
    request: Request,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    portals = list(db.scalars(select(PortalConfig).order_by(PortalConfig.category, PortalConfig.display_name)).all())
    company_sources = list_company_sources_for_user(db, user_id=current_user.id)
    runs = list_user_search_runs(db, user_id=current_user.id, limit=1)
    jobs = list_user_discovered_jobs(db, user_id=current_user.id, limit=100)
    return templates.TemplateResponse(
        request,
        "search.html",
        {
            "current_user": current_user,
            "active_page": "search",
            "portals": portals,
            "company_sources": company_sources,
            "latest_run": runs[0] if runs else None,
            "jobs": jobs,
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
        msg = f"Search completed: {run.total_discovered} new vacancies discovered ({run.total_duplicates_skipped} duplicates skipped)."
        return RedirectResponse(url=f"/search?message={quote_plus(msg)}", status_code=303)
    except ValueError as exc:
        return RedirectResponse(url=f"/search?error={quote_plus(str(exc))}", status_code=303)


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


@router.get("/matches", response_class=HTMLResponse)
def matches_page(
    request: Request,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    resumes = list_user_resumes(db, user_id=current_user.id)
    matches = list_user_matches(db, user_id=current_user.id)
    counts = {
        "excellent": sum(1 for m, _ in matches if m.match_category == MatchCategory.EXCELLENT.value),
        "good": sum(1 for m, _ in matches if m.match_category == MatchCategory.GOOD.value),
        "partial": sum(1 for m, _ in matches if m.match_category == MatchCategory.PARTIAL.value),
        "not_suitable": sum(1 for m, _ in matches if m.match_category == MatchCategory.NOT_SUITABLE.value),
    }
    return templates.TemplateResponse(
        request,
        "matches.html",
        {
            "current_user": current_user,
            "active_page": "matches",
            "resumes": resumes,
            "matches": matches,
            "counts": counts,
            "message": message,
            "error": error,
        },
    )


@router.post("/matches/run")
def matches_run_submit(
    resume_id: str | None = Form(default=None),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        rows = run_job_matching_for_user(db, user=current_user, resume_id=resume_id)
        return RedirectResponse(
            url=f"/matches?message={quote_plus(f'Evaluated {len(rows)} active vacancies.')}",
            status_code=303,
        )
    except (ValueError, LookupError) as exc:
        return RedirectResponse(url=f"/matches?error={quote_plus(str(exc))}", status_code=303)


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard_page(
    request: Request,
    company: str | None = None,
    role: str | None = None,
    location: str | None = None,
    portal: str | None = None,
    status: str | None = None,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    overview = get_dashboard_overview(db, user_id=current_user.id)
    applications = list_application_history(
        db,
        user_id=current_user.id,
        company=company or None,
        role=role or None,
        location=location or None,
        portal=portal or None,
        status=status or None,
    )
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "current_user": current_user,
            "active_page": "dashboard",
            "overview": overview,
            "applications": applications,
            "all_statuses": [s.value for s in ApplicationStatus],
            "filters": {
                "company": company,
                "role": role,
                "location": location,
                "portal": portal,
                "status": status,
            },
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
            url=f"/dashboard?message={quote_plus(f'Application updated: {app_row.status}')}",
            status_code=303,
        )
    except LookupError as exc:
        return RedirectResponse(url=f"/dashboard?error={quote_plus(str(exc))}", status_code=303)


@router.get("/missing-info", response_class=HTMLResponse)
def missing_info_page(
    request: Request,
    message: str | None = None,
    error: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Response:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    pending = list_missing_info_requests(
        db, user_id=current_user.id, status=MissingInfoStatus.PENDING.value
    )
    saved = list_saved_answers(db, user_id=current_user.id)
    return templates.TemplateResponse(
        request,
        "missing_info.html",
        {
            "current_user": current_user,
            "active_page": "missing_info",
            "pending_requests": pending,
            "saved_answers": saved,
            "message": message,
            "error": error,
        },
    )


@router.post("/missing-info/{request_id}/answer")
def missing_info_answer_submit(
    request_id: str,
    answer: str = Form(...),
    save_to_profile: str | None = Form(default=None),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        _req, app_row = answer_missing_info_request(
            db,
            user=current_user,
            request_id=request_id,
            answer_text=answer,
            save_to_profile=(save_to_profile == "true"),
        )
        msg = f"Answer saved. Application moved to '{app_row.status}'."
        return RedirectResponse(url=f"/missing-info?message={quote_plus(msg)}", status_code=303)
    except (ValueError, LookupError) as exc:
        return RedirectResponse(url=f"/missing-info?error={quote_plus(str(exc))}", status_code=303)


@router.post("/missing-info/answers/{answer_id}/delete")
def missing_info_delete_saved_answer(
    answer_id: str,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if current_user is None:
        return RedirectResponse(url="/login", status_code=303)
    try:
        delete_saved_answer(db, user_id=current_user.id, answer_id=answer_id)
        return RedirectResponse(url="/missing-info?message=Saved+answer+deleted.", status_code=303)
    except LookupError as exc:
        return RedirectResponse(url=f"/missing-info?error={quote_plus(str(exc))}", status_code=303)
