"""FastAPI application entrypoint for JobPilot AI."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.applications import router as applications_router
from app.api.auth import router as auth_router
from app.api.health import router as health_router
from app.api.matches import router as matches_router
from app.api.preferences import router as preferences_router
from app.api.profiles import router as profiles_router
from app.api.resumes import router as resumes_router
from app.api.search import router as search_router
from app.core.config import get_settings
from app.core.database import Base, SessionLocal, engine
import app.models  # noqa: F401 - register all ORM models on Base.metadata
from app.scripts.seed_portals import seed_portal_configs
from app.web.routes import router as web_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize schema and seed portal capability registry on startup."""
    settings = get_settings()
    settings.ensure_directories()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_portal_configs(db)
    finally:
        db.close()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        description="AI-Powered Automated Job Search & Application Agent (Python)",
        lifespan=lifespan,
    )
    app.include_router(health_router, prefix="/api/v1")
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(resumes_router, prefix="/api/v1")
    app.include_router(profiles_router, prefix="/api/v1")
    app.include_router(preferences_router, prefix="/api/v1")
    app.include_router(search_router, prefix="/api/v1")
    app.include_router(matches_router, prefix="/api/v1")
    app.include_router(applications_router, prefix="/api/v1")
    app.include_router(web_router)

    return app


app = create_app()
