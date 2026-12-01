"""Authentication REST endpoints: register, login, current user, and account deletion."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE_NAME, get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.auth import AuthTokenResponse, UserLoginRequest, UserPublic, UserRegisterRequest
from app.services.auth_service import authenticate_user, delete_user_account, register_user

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _to_user_public(user: User) -> UserPublic:
    return UserPublic(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        created_at=user.created_at,
    )


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: UserRegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    """Create a new user account and issue a session token."""
    ip = request.client.host if request.client else None
    try:
        user, token = register_user(
            db,
            email=payload.email,
            password=payload.password,
            full_name=payload.full_name,
            ip_address=ip,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
    )
    return AuthTokenResponse(access_token=token, user=_to_user_public(user))


@router.post("/login", response_model=AuthTokenResponse)
def login(
    payload: UserLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    """Authenticate an existing user and issue a session token."""
    ip = request.client.host if request.client else None
    try:
        user, token = authenticate_user(
            db, email=payload.email, password=payload.password, ip_address=ip
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
    )
    return AuthTokenResponse(access_token=token, user=_to_user_public(user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    """Clear browser session cookie."""
    response.delete_cookie(key=SESSION_COOKIE_NAME)


@router.get("/me", response_model=UserPublic)
def get_me(current_user: User = Depends(get_current_user)) -> UserPublic:
    """Return the authenticated user's profile."""
    return _to_user_public(current_user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_me(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Permanently delete the authenticated user's account, files, and all data."""
    delete_user_account(db, user=current_user)
    response.delete_cookie(key=SESSION_COOKIE_NAME)
