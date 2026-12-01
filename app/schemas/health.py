"""Health and capability registry response schemas."""

from pydantic import BaseModel


class PortalCapabilityItem(BaseModel):
    portal_key: str
    display_name: str
    category: str
    support_level: str
    supports_search: bool
    supports_auto_apply: bool
    requires_auth: bool
    notes: str | None = None


class HealthResponse(BaseModel):
    status: str
    app_name: str
    environment: str
    database_connected: bool
    database_dialect: str
    portals_registered: int
