"""Health check and portal capability endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.models.portal import PortalConfig
from app.schemas.health import HealthResponse, PortalCapabilityItem

router = APIRouter(tags=["System & Capabilities"])


@router.get("/health", response_model=HealthResponse)
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    """Verify database connectivity and report system readiness."""
    settings = get_settings()
    db.execute(text("SELECT 1"))
    portal_count = db.scalar(select(func.count(PortalConfig.id))) or 0
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        environment=settings.app_env,
        database_connected=True,
        database_dialect=db.bind.dialect.name if db.bind else "unknown",
        portals_registered=portal_count,
    )


@router.get("/portals/capabilities", response_model=list[PortalCapabilityItem])
def list_portal_capabilities(db: Session = Depends(get_db)) -> list[PortalCapabilityItem]:
    """List all configured job portals and ATS platforms with honest support status."""
    rows = db.scalars(select(PortalConfig).order_by(PortalConfig.category, PortalConfig.display_name)).all()
    return [
        PortalCapabilityItem(
            portal_key=row.portal_key,
            display_name=row.display_name,
            category=row.category,
            support_level=row.support_level,
            supports_search=row.supports_search,
            supports_auto_apply=row.supports_auto_apply,
            requires_auth=row.requires_auth,
            notes=row.notes,
        )
        for row in rows
    ]
