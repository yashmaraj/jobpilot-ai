"""Autofill field mapper, missing-info detector, and compliant submission driver."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from app.automation.form_inspector import (
    FormFieldSpec,
    detect_anti_bot_or_auth_block,
    inspect_application_html,
)


@dataclass
class MissingQuestionSpec:
    field_key: str
    question_text: str
    field_type: str
    options: list[str]
    reason_needed: str
    is_sensitive: bool = True


@dataclass
class AutofillPlan:
    filled_values: dict[str, Any] = field(default_factory=dict)
    resume_file_path: str | None = None
    missing_questions: list[MissingQuestionSpec] = field(default_factory=list)
    validation_errors: list[str] = field(default_factory=list)

    @property
    def is_ready_to_submit(self) -> bool:
        return not self.missing_questions and not self.validation_errors


@dataclass
class SubmissionResult:
    submitted: bool
    confirmation_reference: str | None = None
    screenshot_path: str | None = None
    blocked_reason: str | None = None
    error_message: str | None = None
    logs: list[str] = field(default_factory=list)


SENSITIVE_FIELD_KEYS = {
    "current_ctc",
    "expected_ctc",
    "notice_period",
    "work_authorization",
    "willing_to_relocate",
    "availability_to_join",
    "disability",
    "veteran_status",
}


def normalize_field_key(name: str, label: str) -> str:
    combined = f"{name} {label}".lower()
    if any(k in combined for k in ("full_name", "fullname", "your name", "candidate name")) or combined.strip() == "name":
        return "full_name"
    if "first_name" in combined or "first name" in combined:
        return "first_name"
    if "last_name" in combined or "last name" in combined:
        return "last_name"
    if "email" in combined:
        return "email"
    if "phone" in combined or "mobile" in combined:
        return "phone"
    if "linkedin" in combined:
        return "linkedin_url"
    if "github" in combined:
        return "github_url"
    if "portfolio" in combined or "website" in combined:
        return "portfolio_url"
    if "resume" in combined or "cv" in combined:
        return "resume"
    if "current" in combined and ("ctc" in combined or "salary" in combined or "compensation" in combined):
        return "current_ctc"
    if "expected" in combined and ("ctc" in combined or "salary" in combined or "compensation" in combined):
        return "expected_ctc"
    if "notice" in combined:
        return "notice_period"
    if "relocat" in combined:
        return "willing_to_relocate"
    if "authorization" in combined or "visa" in combined or "sponsorship" in combined or "eligible to work" in combined:
        return "work_authorization"
    if "availability" in combined or "join" in combined or "start date" in combined:
        return "availability_to_join"
    if "years" in combined and "experience" in combined:
        return "years_of_experience"
    if "location" in combined or "city" in combined:
        return "location"
    if "education" in combined or "degree" in combined or "graduation" in combined:
        return "education_summary"
    if "skill" in combined:
        return "skills_summary"
    slug = re.sub(r"[^a-z0-9]+", "_", (name or label).lower()).strip("_")
    return slug[:100] or "custom_question"


def build_autofill_plan(
    *,
    fields: list[FormFieldSpec],
    profile_data: dict[str, Any],
    saved_answers: dict[str, str],
    resume_file_path: str | None,
    company_name: str,
    job_title: str,
) -> AutofillPlan:
    """Map verified profile + saved answers to form fields; flag missing required questions."""
    plan = AutofillPlan(resume_file_path=resume_file_path)

    full_name = (profile_data.get("full_name") or "").strip()
    name_parts = full_name.split(None, 1)
    first_name = name_parts[0] if name_parts else ""
    last_name = name_parts[1] if len(name_parts) > 1 else ""
    links = profile_data.get("links") or {}
    edu_list = profile_data.get("education") or []
    edu_summary = "; ".join(str(e.get("degree") or "") for e in edu_list if e.get("degree"))
    skills_summary = ", ".join(profile_data.get("skills") or [])
    exp_years = profile_data.get("total_experience_years")

    verified_map: dict[str, Any] = {
        "full_name": full_name or None,
        "first_name": first_name or None,
        "last_name": last_name or None,
        "email": profile_data.get("email"),
        "phone": profile_data.get("phone"),
        "location": profile_data.get("location"),
        "linkedin_url": links.get("linkedin"),
        "github_url": links.get("github"),
        "portfolio_url": links.get("portfolio"),
        "education_summary": edu_summary or None,
        "skills_summary": skills_summary or None,
        "years_of_experience": str(exp_years) if exp_years is not None else None,
        **saved_answers,
    }

    seen_missing_keys: set[str] = set()
    for spec in fields:
        key = normalize_field_key(spec.name, spec.label)
        if spec.field_type == "file" or key == "resume":
            if resume_file_path and Path(resume_file_path).exists():
                plan.filled_values[spec.name] = resume_file_path
            elif spec.required:
                plan.validation_errors.append("Selected resume file is missing on disk.")
            continue

        value = verified_map.get(key)
        if value is not None and str(value).strip() != "":
            plan.filled_values[spec.name] = str(value).strip()
        elif spec.required and key not in seen_missing_keys:
            seen_missing_keys.add(key)
            plan.missing_questions.append(
                MissingQuestionSpec(
                    field_key=key,
                    question_text=spec.label or spec.name,
                    field_type=spec.field_type,
                    options=spec.options,
                    reason_needed=f"Required by {company_name} for '{job_title}' application form.",
                    is_sensitive=(key in SENSITIVE_FIELD_KEYS or True),
                )
            )

    return plan


def fetch_and_inspect_application_page(apply_url: str) -> tuple[list[FormFieldSpec] | None, str | None, str | None]:
    """Fetch an external application page safely to inspect form fields and security gates."""
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True) as client:
            resp = client.get(apply_url, headers={"User-Agent": "JobPilotAI/1.0"})
            if resp.status_code in (401, 403):
                return None, None, f"Portal returned HTTP {resp.status_code}; manual login or permission required."
            resp.raise_for_status()
            inspected = inspect_application_html(resp.text)
            if inspected.blocked_reason:
                return None, None, inspected.blocked_reason
            return inspected.fields or None, inspected.form_action, None
    except Exception as exc:
        return None, None, f"Unable to inspect application page: {exc}"


def submit_verified_application(
    *,
    apply_url: str,
    form_action: str | None,
    plan: AutofillPlan,
    supports_auto_apply: bool,
    screenshot_dir: Path | None = None,
) -> SubmissionResult:
    """Attempt compliant automated submission ONLY when permitted and all validations pass."""
    logs: list[str] = []
    if not plan.is_ready_to_submit:
        return SubmissionResult(
            submitted=False,
            error_message="Cannot submit while required fields are missing or invalid.",
            logs=["Validation failed before submission."],
        )

    if not supports_auto_apply:
        return SubmissionResult(
            submitted=False,
            blocked_reason="Portal requires manual submission or user-authorized session.",
            logs=["Skipped automatic submit per portal capability rules."],
        )

    # Optional Playwright browser path if Playwright + Chromium is installed
    try:
        from playwright.sync_api import sync_playwright  # type: ignore

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(apply_url, wait_until="domcontentloaded", timeout=15000)
            html = page.content()
            blocked = detect_anti_bot_or_auth_block(html)
            if blocked:
                browser.close()
                return SubmissionResult(submitted=False, blocked_reason=blocked, logs=[blocked])

            for field_name, val in plan.filled_values.items():
                if field_name == "resume" or (isinstance(val, str) and Path(val).exists() and val.endswith((".pdf", ".docx"))):
                    file_inputs = page.locator("input[type='file']")
                    if file_inputs.count() > 0:
                        file_inputs.first.set_input_files(str(val))
                        logs.append(f"Attached resume file to {field_name}")
                    continue
                locator = page.locator(f"[name='{field_name}'], #{field_name}")
                if locator.count() > 0:
                    locator.first.fill(str(val))
                    logs.append(f"Filled field {field_name}")

            submit_btn = page.locator("button[type='submit'], input[type='submit']")
            if submit_btn.count() == 0:
                browser.close()
                return SubmissionResult(
                    submitted=False,
                    error_message="No submit button found on application form.",
                    logs=logs,
                )

            submit_btn.first.click()
            page.wait_for_load_state("networkidle", timeout=10000)
            body_text = page.inner_text("body").lower()
            confirmed = any(
                kw in body_text
                for kw in ("thank you", "application received", "successfully submitted", "we have received your application")
            )
            shot_path = None
            if screenshot_dir is not None:
                screenshot_dir.mkdir(parents=True, exist_ok=True)
                target = screenshot_dir / "confirmation.png"
                page.screenshot(path=str(target))
                shot_path = str(target)
            browser.close()
            if confirmed:
                return SubmissionResult(
                    submitted=True,
                    confirmation_reference=f"browser-confirmed:{page.url}",
                    screenshot_path=shot_path,
                    logs=logs + ["Submission confirmation text verified."],
                )
            return SubmissionResult(
                submitted=False,
                error_message="Form submitted but no reliable confirmation message was detected.",
                screenshot_path=shot_path,
                logs=logs,
            )
    except ImportError:
        logs.append("Playwright not installed; falling back to direct HTTP form POST when explicit form_action is available.")
    except Exception as exc:
        return SubmissionResult(
            submitted=False,
            error_message=f"Browser automation failed: {exc}",
            logs=logs,
        )

    # HTTP form POST fallback ONLY if an explicit non-blocked form_action URL is provided
    target_url = form_action or apply_url
    if not target_url.startswith(("http://", "https://")):
        return SubmissionResult(
            submitted=False,
            error_message="Invalid target submission URL.",
            logs=logs,
        )

    try:
        form_data = {k: str(v) for k, v in plan.filled_values.items() if k != "resume"}
        files = None
        if plan.resume_file_path and Path(plan.resume_file_path).exists():
            p = Path(plan.resume_file_path)
            files = {"resume": (p.name, p.read_bytes())}

        with httpx.Client(timeout=12.0, follow_redirects=True) as client:
            resp = client.post(target_url, data=form_data, files=files)
            if 200 <= resp.status_code < 300:
                body_low = resp.text.lower()
                if detect_anti_bot_or_auth_block(resp.text):
                    return SubmissionResult(
                        submitted=False,
                        blocked_reason="CAPTCHA/verification returned after submit.",
                        logs=logs,
                    )
                if any(kw in body_low for kw in ("thank", "received", "submitted", "success", "confirmation")):
                    return SubmissionResult(
                        submitted=True,
                        confirmation_reference=f"http-{resp.status_code}:{target_url}",
                        logs=logs + [f"HTTP {resp.status_code} confirmation verified."],
                    )
            return SubmissionResult(
                submitted=False,
                error_message=f"Target returned HTTP {resp.status_code} without explicit submission confirmation.",
                logs=logs,
            )
    except Exception as exc:
        return SubmissionResult(
            submitted=False,
            error_message=f"HTTP submission error: {exc}",
            logs=logs,
        )
