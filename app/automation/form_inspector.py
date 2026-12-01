"""Form schema inspection, CAPTCHA/OTP barrier detection, and HTML form field extraction."""

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser


CAPTCHA_OR_AUTH_SIGNALS = (
    "g-recaptcha",
    "h-captcha",
    "cf-turnstile",
    "recaptcha/api.js",
    "verify you are human",
    "enter otp",
    "two-factor",
    "sign in to apply",
)


@dataclass
class FormFieldSpec:
    name: str
    label: str
    field_type: str = "text"  # text | email | tel | url | file | select | textarea | number | boolean
    required: bool = False
    options: list[str] = field(default_factory=list)


@dataclass
class FormInspectionResult:
    form_action: str | None
    method: str
    fields: list[FormFieldSpec]
    blocked_reason: str | None = None
    is_automated_submission_permitted: bool = True


class _HTMLFormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_form = False
        self.form_action: str | None = None
        self.form_method: str = "POST"
        self.labels: dict[str, str] = {}
        self.current_label_for: str | None = None
        self.current_label_chunks: list[str] = []
        self.raw_fields: list[dict] = []
        self.current_select: dict | None = None
        self.current_option_val: str | None = None
        self.current_option_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()
        if t == "form" and not self.in_form:
            self.in_form = True
            self.form_action = attr_map.get("action") or None
            self.form_method = (attr_map.get("method") or "POST").upper()
        elif t == "label":
            self.current_label_for = attr_map.get("for") or None
            self.current_label_chunks = []
        elif t in {"input", "textarea", "select"}:
            name = attr_map.get("name") or attr_map.get("id") or ""
            ftype = (attr_map.get("type") or ("textarea" if t == "textarea" else ("select" if t == "select" else "text"))).lower()
            if ftype in {"hidden", "submit", "button", "reset"}:
                return
            field_dict = {
                "id": attr_map.get("id") or name,
                "name": name or attr_map.get("id") or "",
                "field_type": ftype,
                "required": ("required" in attr_map) or (attr_map.get("aria-required") == "true"),
                "label": attr_map.get("aria-label") or attr_map.get("placeholder") or "",
                "options": [],
            }
            if t == "select":
                self.current_select = field_dict
            else:
                if field_dict["name"]:
                    self.raw_fields.append(field_dict)
        elif t == "option" and self.current_select is not None:
            self.current_option_val = attr_map.get("value") or ""
            self.current_option_chunks = []

    def handle_data(self, data: str) -> None:
        if self.current_label_for is not None:
            self.current_label_chunks.append(data)
        if self.current_option_val is not None:
            self.current_option_chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "label" and self.current_label_for is not None:
            text = re.sub(r"\s+", " ", "".join(self.current_label_chunks)).strip(" *:")
            if text:
                self.labels[self.current_label_for] = text
            self.current_label_for = None
            self.current_label_chunks = []
        elif t == "option" and self.current_select is not None and self.current_option_val is not None:
            label = re.sub(r"\s+", " ", "".join(self.current_option_chunks)).strip()
            val = self.current_option_val or label
            if val:
                self.current_select["options"].append(val)
            self.current_option_val = None
            self.current_option_chunks = []
        elif t == "select" and self.current_select is not None:
            if self.current_select["name"]:
                self.raw_fields.append(self.current_select)
            self.current_select = None


def detect_anti_bot_or_auth_block(html: str) -> str | None:
    """Detect CAPTCHA, anti-bot gates, or mandatory portal logins without bypassing them."""
    low = (html or "").lower()
    for signal in CAPTCHA_OR_AUTH_SIGNALS:
        if signal in low:
            return f"Blocked by platform security/verification control ({signal}); manual user action required."
    return None


def inspect_application_html(html: str) -> FormInspectionResult:
    """Parse application HTML form fields and detect anti-bot/login restrictions."""
    blocked = detect_anti_bot_or_auth_block(html)
    parser = _HTMLFormParser()
    parser.feed(html or "")

    specs: list[FormFieldSpec] = []
    for raw in parser.raw_fields:
        label = parser.labels.get(raw["id"]) or parser.labels.get(raw["name"]) or raw["label"] or raw["name"]
        specs.append(
            FormFieldSpec(
                name=raw["name"],
                label=label,
                field_type=raw["field_type"],
                required=bool(raw["required"]),
                options=raw["options"],
            )
        )

    return FormInspectionResult(
        form_action=parser.form_action,
        method=parser.form_method,
        fields=specs,
        blocked_reason=blocked,
        is_automated_submission_permitted=(blocked is None),
    )


def default_ats_form_fields() -> list[FormFieldSpec]:
    """Standard ATS application fields used when portal API doesn't expose raw HTML form schema."""
    return [
        FormFieldSpec(name="full_name", label="Full Name", field_type="text", required=True),
        FormFieldSpec(name="email", label="Email Address", field_type="email", required=True),
        FormFieldSpec(name="phone", label="Phone Number", field_type="tel", required=True),
        FormFieldSpec(name="location", label="Current City / Location", field_type="text", required=True),
        FormFieldSpec(name="resume", label="Resume Attachment", field_type="file", required=True),
        FormFieldSpec(name="linkedin_url", label="LinkedIn Profile", field_type="url", required=False),
        FormFieldSpec(name="github_url", label="GitHub Profile", field_type="url", required=False),
        FormFieldSpec(name="years_of_experience", label="Total Years of Experience", field_type="number", required=True),
        FormFieldSpec(name="notice_period", label="Notice Period (Days)", field_type="text", required=True),
        FormFieldSpec(name="expected_ctc", label="Expected CTC / Compensation", field_type="text", required=True),
        FormFieldSpec(name="work_authorization", label="Work Authorization Status", field_type="text", required=True),
    ]
