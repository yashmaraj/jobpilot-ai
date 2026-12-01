"""Connector registry mapping portal keys to modular connector instances."""

from app.connectors.ats_connectors import (
    AshbyConnector,
    GreenhouseConnector,
    LeverConnector,
    SmartRecruitersConnector,
)
from app.connectors.base import BaseJobConnector
from app.connectors.career_page_connector import CompanyCareerPageConnector
from app.connectors.public_feeds_connector import RemotivePublicFeedConnector
from app.connectors.restricted_portals import build_restricted_connectors


def get_all_connectors() -> dict[str, BaseJobConnector]:
    connectors: list[BaseJobConnector] = [
        GreenhouseConnector(),
        LeverConnector(),
        AshbyConnector(),
        SmartRecruitersConnector(),
        CompanyCareerPageConnector(),
        RemotivePublicFeedConnector(),
        *build_restricted_connectors(),
    ]
    return {c.portal_key: c for c in connectors}
