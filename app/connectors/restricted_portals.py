"""Backwards-compatible alias exporting primary/secondary portal connectors."""

from app.connectors.base import BaseJobConnector
from app.connectors.portal_connectors import (
    CompliantPortalConnector as RestrictedPortalConnector,
    build_primary_portal_connectors,
    build_secondary_portal_connectors,
)


def build_restricted_connectors() -> list[BaseJobConnector]:
    return [*build_primary_portal_connectors(), *build_secondary_portal_connectors()]


__all__ = ["RestrictedPortalConnector", "build_restricted_connectors"]
