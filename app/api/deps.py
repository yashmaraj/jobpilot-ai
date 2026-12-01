"""FastAPI authentication and per-user isolation dependencies."""

from fastapi import Cookie, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.user import User

SESSION_COOKIE_NAME = "jobpilot_session"


def _extract_token(
    authorization: str | None = Header(default=None),
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip()
    if session_cookie:
        return session_cookie.strip()
    return None


def get_current_user(
    token: str | None = Depends(_extract_token),
    db: Session = Depends(get_db),
) -> User:
    """Resolve and verify the currently authenticated user, enforcing account isolation."""
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = decode_access_token(token)
        user_id = claims.get("sub")
        if not user_id:
            raise ValueError("Missing subject claim.")
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User session is invalid or inactive.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_optional_user(
    token: str | None = Depends(_extract_token),
    db: Session = Depends(get_db),
) -> User | None:
    """Return authenticated user if valid token/cookie exists, else None (for web redirects)."""
    if not token:
        return None
    try:
        claims = decode_access_token(token)
        user_id = claims.get("sub")
        if not user_id:
            return None
        return db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
    except ValueError:
        return None
