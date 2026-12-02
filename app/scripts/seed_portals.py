"""Seed the honest portal and ATS capability registry."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import PortalSupportLevel
from app.models.portal import CompanyCareerSource, PortalConfig

DEFAULT_PORTALS: list[dict] = [
    # Applicant Tracking Systems (Official public job-board APIs & permitted ATS forms)
    {
        "portal_key": "greenhouse",
        "display_name": "Greenhouse ATS",
        "category": "ats",
        "support_level": PortalSupportLevel.API_SUPPORTED.value,
        "supports_search": True,
        "supports_auto_apply": True,
        "requires_auth": False,
        "rate_limit_rpm": 30,
        "notes": "Public job board API supported; automated form fill supported where CAPTCHA is absent.",
    },
    {
        "portal_key": "lever",
        "display_name": "Lever ATS",
        "category": "ats",
        "support_level": PortalSupportLevel.API_SUPPORTED.value,
        "supports_search": True,
        "supports_auto_apply": True,
        "requires_auth": False,
        "rate_limit_rpm": 30,
        "notes": "Public postings API supported; permitted Playwright form autofill when CAPTCHA-free.",
    },
    {
        "portal_key": "ashby",
        "display_name": "Ashby ATS",
        "category": "ats",
        "support_level": PortalSupportLevel.API_SUPPORTED.value,
        "supports_search": True,
        "supports_auto_apply": True,
        "requires_auth": False,
        "rate_limit_rpm": 25,
        "notes": "Public Ashby job board API supported; assisted/permitted autofill supported.",
    },
    {
        "portal_key": "smartrecruiters",
        "display_name": "SmartRecruiters",
        "category": "ats",
        "support_level": PortalSupportLevel.API_SUPPORTED.value,
        "supports_search": True,
        "supports_auto_apply": False,
        "requires_auth": False,
        "rate_limit_rpm": 20,
        "notes": "Public postings API supported for discovery; external application requires user review/submit.",
    },
    {
        "portal_key": "workday",
        "display_name": "Workday",
        "category": "ats",
        "support_level": PortalSupportLevel.REQUIRES_USER_AUTH.value,
        "supports_search": True,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Company Workday portals require per-company account login; assisted autofill only after user login.",
    },
    {
        "portal_key": "icims",
        "display_name": "iCIMS",
        "category": "ats",
        "support_level": PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value,
        "supports_search": True,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Discovery supported on public career pages; manual submission required due to account/OTP gates.",
    },
    {
        "portal_key": "company_career_page",
        "display_name": "Company Career Websites",
        "category": "career_page",
        "support_level": PortalSupportLevel.PERMITTED_AUTOMATION.value,
        "supports_search": True,
        "supports_auto_apply": True,
        "requires_auth": False,
        "rate_limit_rpm": 15,
        "notes": "Crawls structured JSON-LD JobPosting & ATS embeds on configured company career pages.",
    },
    # Major Job Portals (honest status: discovery/official feeds vs login/CAPTCHA protected portals)
    {
        "portal_key": "remotive_remoteok_public",
        "display_name": "Public Remote & Tech Feeds",
        "category": "portal",
        "support_level": PortalSupportLevel.API_SUPPORTED.value,
        "supports_search": True,
        "supports_auto_apply": False,
        "requires_auth": False,
        "rate_limit_rpm": 20,
        "notes": "Open public job APIs for discovery; redirects to official ATS or company application URL.",
    },
    {
        "portal_key": "naukri",
        "display_name": "Naukri",
        "category": "portal",
        "support_level": PortalSupportLevel.REQUIRES_USER_AUTH.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Protected by login/OTP/anti-bot controls; requires user-authorized session or manual action.",
    },
    {
        "portal_key": "linkedin",
        "display_name": "LinkedIn Jobs",
        "category": "portal",
        "support_level": PortalSupportLevel.REQUIRES_USER_AUTH.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Login/rate-limit/ToS restricted; no automated bypassing. Manual apply or official partner API only.",
    },
    {
        "portal_key": "indeed",
        "display_name": "Indeed",
        "category": "portal",
        "support_level": PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Protected by Cloudflare/anti-bot gates; requires manual action or official publisher API key.",
    },
    {
        "portal_key": "wellfound",
        "display_name": "Wellfound",
        "category": "portal",
        "support_level": PortalSupportLevel.REQUIRES_USER_AUTH.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Requires authenticated user session; manual apply recommended.",
    },
    {
        "portal_key": "glassdoor",
        "display_name": "Glassdoor",
        "category": "portal",
        "support_level": PortalSupportLevel.UNAVAILABLE.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 5,
        "notes": "Unavailable for automated scraping/apply due to strict anti-bot and login protections.",
    },
    {
        "portal_key": "foundit",
        "display_name": "Foundit",
        "category": "portal",
        "support_level": PortalSupportLevel.REQUIRES_USER_AUTH.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Requires user login/OTP; manual action required.",
    },
    {
        "portal_key": "shine",
        "display_name": "Shine",
        "category": "portal",
        "support_level": PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Manual portal login required.",
    },
    {
        "portal_key": "freshersworld",
        "display_name": "Freshersworld",
        "category": "portal",
        "support_level": PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Manual action required for account-gated applications.",
    },
    {
        "portal_key": "cutshort",
        "display_name": "Cutshort",
        "category": "portal",
        "support_level": PortalSupportLevel.REQUIRES_USER_AUTH.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Requires user OTP/login session; manual apply.",
    },
    {
        "portal_key": "internshala",
        "display_name": "Internshala",
        "category": "portal",
        "support_level": PortalSupportLevel.REQUIRES_USER_AUTH.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Protected by login/CAPTCHA; manual action required.",
    },
    {
        "portal_key": "ziprecruiter",
        "display_name": "ZipRecruiter",
        "category": "portal",
        "support_level": PortalSupportLevel.DISCOVERY_ONLY_MANUAL_APPLY.value,
        "supports_search": True,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Primary #4 source; public search checked compliantly without bypassing bot checks.",
    },
    {
        "portal_key": "instahyre",
        "display_name": "Instahyre",
        "category": "portal",
        "support_level": PortalSupportLevel.REQUIRES_USER_AUTH.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Secondary source; requires authenticated Instahyre session.",
    },
    {
        "portal_key": "hirist",
        "display_name": "Hirist",
        "category": "portal",
        "support_level": PortalSupportLevel.REQUIRES_USER_AUTH.value,
        "supports_search": False,
        "supports_auto_apply": False,
        "requires_auth": True,
        "rate_limit_rpm": 10,
        "notes": "Secondary source; requires authenticated Hirist session.",
    },
]


DEFAULT_COMPANY_SOURCES: list[dict] = [
    {
        "company_name": "Anthropic",
        "company_sector": "AI/ML",
        "career_url": "https://boards.greenhouse.io/anthropic",
        "ats_type": "greenhouse",
        "board_token": "anthropic",
    },
    {
        "company_name": "Scale AI",
        "company_sector": "AI/ML",
        "career_url": "https://boards.greenhouse.io/scaleai",
        "ats_type": "greenhouse",
        "board_token": "scaleai",
    },
    {
        "company_name": "Postman",
        "company_sector": "SaaS / Developer Tools",
        "career_url": "https://boards.greenhouse.io/postman",
        "ats_type": "greenhouse",
        "board_token": "postman",
    },
    {
        "company_name": "Cohere",
        "company_sector": "AI/ML",
        "career_url": "https://jobs.ashbyhq.com/cohere",
        "ats_type": "ashby",
        "board_token": "cohere",
    },
]


def seed_portal_configs(db: Session) -> int:
    """Insert missing portal capability records and default company career boards."""
    existing_keys = set(db.scalars(select(PortalConfig.portal_key)).all())
    inserted = 0
    for item in DEFAULT_PORTALS:
        if item["portal_key"] not in existing_keys:
            db.add(PortalConfig(**item))
            inserted += 1

    existing_companies = set(
        db.scalars(
            select(CompanyCareerSource.company_name).where(CompanyCareerSource.user_id.is_(None))
        ).all()
    )
    for comp in DEFAULT_COMPANY_SOURCES:
        if comp["company_name"] not in existing_companies:
            db.add(CompanyCareerSource(user_id=None, **comp))
            inserted += 1

    if inserted:
        db.commit()
    return inserted
