"""Honest status connectors for auth-gated, manual-only, or unavailable portals."""

from app.connectors.base import BaseJobConnector, ConnectorSearchResult, JobSearchQuery
from app.core.enums import PortalSupportLevel


class RestrictedPortalConnector(BaseJobConnector):
    """Reports honest capability limits without bypassing CAPTCHA, OTP, or login gates."""

    def __init__(
        self,
        *,
        portal_key: str,
        display_name: str,
        support_level: str,
        reason: str,
    ) -> None:
        self.portal_key = portal_key
        self.display_name = display_name
        self.support_level = support_level
        self.reason = reason

    def search_jobs(self, query: JobSearchQuery) -> ConnectorSearchResult:
        status = (
            "unavailable"
            if self.support_level == PortalSupportLevel.UNAVAILABLE.value
            else "skipped_auth_required"
        )
        return ConnectorSearchResult(
            portal_key=self.portal_key,
            display_name=self.display_name,
            support_level=self.support_level,
            status=status,
            jobs=[],
            note=self.reason,
        )


def build_restricted_connectors() -> list[BaseJobConnector]:
    return [
        RestrictedPortalConnector(
            portal_key="naukri",
            display_name="Naukri",
            support_level=PortalSupportLevel.REQUIRES_USER_AUTH.value,
            reason="Requires user-authorized Naukri session/OTP; automated scraping or CAPTCHA bypass is disabled.",
        ),
        RestrictedPortalConnector(
            portal_key="linkedin",
            display_name="LinkedIn Jobs",
            support_level=PortalSupportLevel.REQUIRES_USER_AUTH.value,
            reason="Requires LinkedIn authentication/official partner API; manual apply supported.",
        ),
        RestrictedPortalConnector(
            portal_key="indeed",
            display_name="Indeed",
            support_level=PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value,
            reason="Protected by anti-bot challenge; requires official Indeed Publisher API or manual action.",
        ),
        RestrictedPortalConnector(
            portal_key="foundit",
            display_name="Foundit",
            support_level=PortalSupportLevel.REQUIRES_USER_AUTH.value,
            reason="Requires authenticated Foundit session; manual action required.",
        ),
        RestrictedPortalConnector(
            portal_key="shine",
            display_name="Shine",
            support_level=PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value,
            reason="Requires manual portal login.",
        ),
        RestrictedPortalConnector(
            portal_key="glassdoor",
            display_name="Glassdoor",
            support_level=PortalSupportLevel.UNAVAILABLE.value,
            reason="Unavailable for automated discovery/apply due to anti-bot and login protections.",
        ),
        RestrictedPortalConnector(
            portal_key="wellfound",
            display_name="Wellfound",
            support_level=PortalSupportLevel.REQUIRES_USER_AUTH.value,
            reason="Requires user login session; manual apply.",
        ),
        RestrictedPortalConnector(
            portal_key="freshersworld",
            display_name="Freshersworld",
            support_level=PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value,
            reason="Requires manual action on portal.",
        ),
        RestrictedPortalConnector(
            portal_key="cutshort",
            display_name="Cutshort",
            support_level=PortalSupportLevel.REQUIRES_USER_AUTH.value,
            reason="Requires OTP login session; manual apply.",
        ),
        RestrictedPortalConnector(
            portal_key="internshala",
            display_name="Internshala",
            support_level=PortalSupportLevel.REQUIRES_USER_AUTH.value,
            reason="Protected by login/CAPTCHA; manual action required.",
        ),
        RestrictedPortalConnector(
            portal_key="workday",
            display_name="Workday",
            support_level=PortalSupportLevel.REQUIRES_USER_AUTH.value,
            reason="Company-specific Workday accounts require user login before assisted autofill.",
        ),
        RestrictedPortalConnector(
            portal_key="icims",
            display_name="iCIMS",
            support_level=PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value,
            reason="Requires per-company candidate login; manual submission required.",
        ),
    ]
