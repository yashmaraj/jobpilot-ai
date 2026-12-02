"""Three-question preference setup REST endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.preference import PreferredLocation, PreferredRole
from app.models.user import User
from app.schemas.preference import (
    DurationPreferenceUpdate,
    ExtendedJobPreferencesUpdate,
    LocationPreferenceCreate,
    LocationPreferenceResponse,
    LocationPreferenceUpdate,
    PreferencesSummaryResponse,
    RolePreferenceInput,
    RolePreferenceResponse,
    ThreeQuestionSetupRequest,
)
from app.services.preference_service import (
    add_user_location,
    delete_user_location,
    delete_user_role,
    get_ai_role_suggestions_for_user,
    get_or_create_job_preference,
    list_user_locations,
    list_user_roles,
    save_complete_three_question_setup,
    set_search_duration,
    update_extended_preferences,
    update_user_location,
    upsert_user_roles,
)

router = APIRouter(prefix="/preferences", tags=["Initial 3-Question Preferences"])


def _to_loc_resp(loc: PreferredLocation) -> LocationPreferenceResponse:
    return LocationPreferenceResponse(
        id=loc.id,
        city_or_region=loc.city_or_region,
        state=loc.state,
        country=loc.country,
        work_modes=loc.work_modes_json or [],
        priority_order=loc.priority_order,
        created_at=loc.created_at,
    )


def _to_role_resp(role: PreferredRole) -> RolePreferenceResponse:
    return RolePreferenceResponse(
        id=role.id,
        role_title=role.role_title,
        is_ai_suggested=role.is_ai_suggested,
        priority_rank=role.priority_rank,
        is_active=role.is_active,
    )


@router.get("", response_model=PreferencesSummaryResponse)
def get_preferences_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PreferencesSummaryResponse:
    """Return the exact 3 setup questions, saved preferences, and AI-suggested roles."""
    pref = get_or_create_job_preference(db, user_id=current_user.id)
    locations = list_user_locations(db, user_id=current_user.id)
    roles = list_user_roles(db, user_id=current_user.id)
    suggestions = get_ai_role_suggestions_for_user(db, user_id=current_user.id)
    return PreferencesSummaryResponse(
        locations=[_to_loc_resp(l) for l in locations],
        roles=[_to_role_resp(r) for r in roles],
        ai_suggested_roles=suggestions,
        search_duration_days=pref.search_duration_days,
        experience_level=pref.experience_level,
        preferred_work_modes=pref.preferred_work_modes_json or [],
        employment_types=pref.employment_types_json or [],
        salary_expectation=pref.salary_expectation,
        preferred_skills=pref.preferred_skills_json or [],
        setup_completed=pref.setup_completed,
        ready_for_workflow=pref.setup_completed,
    )


@router.post("/setup", response_model=PreferencesSummaryResponse)
def submit_three_question_setup(
    payload: ThreeQuestionSetupRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PreferencesSummaryResponse:
    """Save all 3 setup questions at once and mark the user ready for automated job search."""
    try:
        save_complete_three_question_setup(
            db,
            user=current_user,
            locations=[loc.model_dump() for loc in payload.locations],
            roles=[r.model_dump() for r in payload.roles],
            search_duration_days=payload.search_duration_days,
            experience_level=payload.experience_level,
            preferred_work_modes=list(payload.preferred_work_modes),
            employment_types=payload.employment_types,
            salary_expectation=payload.salary_expectation,
            preferred_skills=payload.preferred_skills,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return get_preferences_summary(current_user=current_user, db=db)


@router.put("/extended", response_model=PreferencesSummaryResponse)
def put_extended_preferences(
    payload: ExtendedJobPreferencesUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PreferencesSummaryResponse:
    """Update Experience Level, Work Modes, Employment Type, Expected Salary, and Preferred Skills."""
    update_extended_preferences(
        db,
        user_id=current_user.id,
        experience_level=payload.experience_level,
        preferred_work_modes=list(payload.preferred_work_modes) if payload.preferred_work_modes is not None else None,
        employment_types=payload.employment_types,
        salary_expectation=payload.salary_expectation,
        preferred_skills=payload.preferred_skills,
    )
    return get_preferences_summary(current_user=current_user, db=db)


@router.post("/locations", response_model=LocationPreferenceResponse, status_code=status.HTTP_201_CREATED)
def add_location(
    payload: LocationPreferenceCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LocationPreferenceResponse:
    loc = add_user_location(
        db,
        user_id=current_user.id,
        city_or_region=payload.city_or_region,
        state=payload.state,
        country=payload.country,
        work_modes=list(payload.work_modes),
        priority_order=payload.priority_order,
    )
    return _to_loc_resp(loc)


@router.put("/locations/{location_id}", response_model=LocationPreferenceResponse)
def edit_location(
    location_id: str,
    payload: LocationPreferenceUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LocationPreferenceResponse:
    try:
        loc = update_user_location(
            db,
            user_id=current_user.id,
            location_id=location_id,
            **payload.model_dump(exclude_unset=True),
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_loc_resp(loc)


@router.delete("/locations/{location_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_location(
    location_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    try:
        delete_user_location(db, user_id=current_user.id, location_id=location_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.put("/roles", response_model=list[RolePreferenceResponse])
def save_roles(
    payload: list[RolePreferenceInput],
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RolePreferenceResponse]:
    try:
        rows = upsert_user_roles(
            db,
            user_id=current_user.id,
            roles=[r.model_dump() for r in payload],
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return [_to_role_resp(r) for r in rows]


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_role(
    role_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    try:
        delete_user_role(db, user_id=current_user.id, role_id=role_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.put("/duration")
def update_duration(
    payload: DurationPreferenceUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    pref = set_search_duration(
        db, user_id=current_user.id, search_duration_days=payload.search_duration_days
    )
    return {
        "search_duration_days": pref.search_duration_days,
        "setup_completed": pref.setup_completed,
    }
