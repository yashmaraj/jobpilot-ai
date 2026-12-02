"""Ordered connector registry: Primary 6 sources first, then Secondary sources."""

from app.connectors.ats_connectors import (
    AshbyConnector,
    GreenhouseConnector,
    LeverConnector,
    SmartRecruitersConnector,
)
from app.connectors.base import BaseJobConnector
from app.connectors.career_page_connector import CompanyCareerPageConnector
from app.connectors.portal_connectors import (
    build_primary_portal_connectors,
    build_secondary_portal_connectors,
)
from app.connectors.public_feeds_connector import RemotivePublicFeedConnector

# Exact ordered primary keys (#1-#6, where #6 covers official company career sites & official ATS boards)
PRIMARY_PORTAL_ORDER: tuple[str, ...] = (
    "naukri",
    "indeed",
    "wellfound",
    "ziprecruiter",
    "linkedin",
    "company_career_page",
    "greenhouse",
    "lever",
    "ashby",
    "smartrecruiters",
)

SECONDARY_PORTAL_ORDER: tuple[str, ...] = (
    "foundit",
    "glassdoor",
    "shine",
    "cutshort",
    "instahyre",
    "hirist",
    "freshersworld",
    "internshala",
    "workday",
    "icims",
    "remotive_remoteok_public",
)


def get_ordered_connectors() -> list[BaseJobConnector]:
    """Return connectors strictly ordered: Primary 1..6 first, then Secondary."""
    by_key: dict[str, BaseJobConnector] = {}
    for c in [
        *build_primary_portal_connectors(),
        CompanyCareerPageConnector(),
        GreenhouseConnector(),
        LeverConnector(),
        AshbyConnector(),
        SmartRecruitersConnector(),
        *build_secondary_portal_connectors(),
        RemotivePublicFeedConnector(),
    ]:
        by_key[c.portal_key] = c

    ordered: list[BaseJobConnector] = []
    for key in (*PRIMARY_PORTAL_ORDER, *SECONDARY_PORTAL_ORDER):
        if key in by_key:
            ordered.append(by_key[key])
    return ordered


def get_all_connectors() -> dict[str, BaseJobConnector]:
    """Return ordered dict preserving exact Primary -> Secondary iteration order."""
    return {c.portal_key: c for c in get_ordered_connectors()}
