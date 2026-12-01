"""Intelligent resume-to-job matching, pure-Python TF-IDF similarity, and eligibility validation."""

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from app.ai.resume_parser import SKILL_CANONICAL_MAP
from app.core.enums import MatchCategory, WorkMode

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "you", "your", "are", "will",
    "have", "has", "our", "we", "in", "on", "of", "to", "a", "an", "as", "or", "is", "be",
    "at", "by", "into", "using", "work", "experience", "team", "role", "job", "skills",
}


@dataclass
class MatchEvaluation:
    match_score: float
    match_category: str
    eligibility_passed: bool
    eligibility_notes: str
    score_breakdown: dict[str, float]
    match_reasons: list[str]
    missing_skills: list[str]


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9+#.]{2,}", (text or "").lower())
    return [t for t in tokens if t not in STOPWORDS]


def cosine_tfidf_similarity(text_a: str, text_b: str) -> float:
    """Compute pure-Python TF-IDF cosine similarity between two documents (0.0 to 1.0)."""
    toks_a = _tokenize(text_a)
    toks_b = _tokenize(text_b)
    if not toks_a or not toks_b:
        return 0.0

    tf_a = Counter(toks_a)
    tf_b = Counter(toks_b)
    vocab = set(tf_a).union(tf_b)
    # 2-document smoothed IDF
    vec_a: dict[str, float] = {}
    vec_b: dict[str, float] = {}
    for term in vocab:
        df = (1 if term in tf_a else 0) + (1 if term in tf_b else 0)
        idf = math.log((2 + 1) / (df + 1)) + 1.0
        vec_a[term] = (tf_a.get(term, 0) / len(toks_a)) * idf
        vec_b[term] = (tf_b.get(term, 0) / len(toks_b)) * idf

    dot = sum(vec_a[t] * vec_b[t] for t in vocab)
    norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
    norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return round(min(1.0, max(0.0, dot / (norm_a * norm_b))), 4)


def extract_job_skills(text: str) -> list[str]:
    """Extract canonical technical skills mentioned in a job posting."""
    low = (text or "").lower()
    found: list[str] = []
    seen: set[str] = set()
    for alias, canonical in SKILL_CANONICAL_MAP.items():
        pattern = rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])"
        if re.search(pattern, low) and canonical not in seen:
            seen.add(canonical)
            found.append(canonical)
    return found


def extract_required_experience_years(text: str) -> tuple[float | None, bool]:
    """Return (min_years_required, is_fresher_friendly)."""
    low = (text or "").lower()
    is_fresher = bool(re.search(r"\b(fresher|entry[\s-]?level|graduate|0\s*[-–]\s*[12]\s*years?|intern)\b", low))

    range_match = re.search(r"(\d+(?:\.\d+)?)\s*[-–to]+\s*(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)", low)
    if range_match:
        return float(range_match.group(1)), is_fresher

    min_match = re.search(r"(?:minimum|at\s+least|min\.?)?\s*(\d+(?:\.\d+)?)\s*\+\s*(?:years?|yrs?)", low)
    if min_match:
        return float(min_match.group(1)), is_fresher

    plain_match = re.search(r"(\d+(?:\.\d+)?)\s+(?:years?|yrs?)\s+(?:of\s+)?experience", low)
    if plain_match:
        return float(plain_match.group(1)), is_fresher

    return (0.0 if is_fresher else None), is_fresher


def evaluate_location_and_work_mode(
    *,
    job_location: str,
    job_work_mode: str,
    preferred_locations: list[dict[str, Any]],
) -> tuple[float, bool, str]:
    """Compare job location & work mode against user's per-city Question 1 preferences."""
    if not preferred_locations:
        return 100.0, True, "No location restrictions configured."

    job_loc_low = (job_location or "").lower()
    job_mode = (job_work_mode or WorkMode.UNKNOWN.value).lower()

    best_score = 0.0
    for pref in preferred_locations:
        city = (pref.get("city_or_region") or "").strip().lower()
        country = (pref.get("country") or "").strip().lower()
        allowed_modes = [m.lower() for m in (pref.get("work_modes") or [])]

        is_anywhere = city.startswith("anywhere") or city in {"remote", "global", "worldwide"}
        city_match = is_anywhere or (city and city in job_loc_low) or (country and country in job_loc_low)
        if not city_match and job_mode == WorkMode.REMOTE.value and WorkMode.REMOTE.value in allowed_modes:
            # Remote job is compatible when user prefers Remote anywhere or Remote in same country
            if is_anywhere or not country or country in job_loc_low or "remote" in job_loc_low or "unspecified" in job_loc_low:
                city_match = True

        if city_match:
            if not allowed_modes or job_mode == WorkMode.UNKNOWN.value or job_mode in allowed_modes:
                return 100.0, True, f"Matches preferred location '{pref.get('city_or_region')}' ({job_mode})."
            best_score = max(best_score, 30.0)

    if best_score > 0:
        return best_score, False, f"Work mode '{job_mode}' for '{job_location}' does not match allowed modes for that city."
    return 0.0, False, f"Location '{job_location}' ({job_mode}) is outside preferred locations."


def evaluate_education_fit(candidate_education: list[dict[str, Any]], job_text: str) -> tuple[float, bool, str]:
    """Check mandatory degree requirements against candidate education."""
    low = (job_text or "").lower()
    edu_text = " ".join(
        f"{item.get('degree', '')} {item.get('institution', '')}" for item in (candidate_education or [])
    ).lower()

    requires_phd = bool(re.search(r"\b(ph\.?d\.?\s+required|must\s+hold\s+a\s+ph\.?d)\b", low))
    has_phd = bool(re.search(r"\b(ph\.?d|doctorate)\b", edu_text))
    if requires_phd and not has_phd:
        return 20.0, False, "Job strictly requires a Ph.D."

    requires_degree = bool(re.search(r"\b(bachelor|b\.?tech|b\.?e\.?|master|m\.?tech|m\.?sc|degree)\b", low))
    if not requires_degree:
        return 90.0, True, "No strict degree barrier specified."
    if edu_text.strip():
        return 100.0, True, "Candidate education meets degree criteria."
    return 50.0, True, "Degree mentioned in posting; verify education section in profile."


def evaluate_job_match(
    *,
    resume_raw_text: str,
    candidate_skills: list[str],
    candidate_experience_years: float,
    candidate_education: list[dict[str, Any]],
    preferred_roles: list[str],
    preferred_locations: list[dict[str, Any]],
    job_title: str,
    job_location: str,
    job_work_mode: str,
    job_description: str,
    job_requirements: str | None = None,
    job_experience_required: str | None = None,
    job_salary_text: str | None = None,
) -> MatchEvaluation:
    """Compute 0-100 Job Match Score, category, eligibility status, and clear explanations."""
    full_job_text = f"{job_title}\n{job_description}\n{job_requirements or ''}\n{job_experience_required or ''}"
    job_skills = extract_job_skills(full_job_text)
    cand_skill_set = {s.lower(): s for s in candidate_skills}

    matched_skills = [s for s in job_skills if s.lower() in cand_skill_set]
    missing_skills = [s for s in job_skills if s.lower() not in cand_skill_set]

    if job_skills:
        skills_score = (len(matched_skills) / len(job_skills)) * 100.0
    else:
        skills_score = 70.0 if candidate_skills else 40.0

    # Role alignment
    role_score = 45.0
    title_low = (job_title or "").lower()
    for rank_idx, role in enumerate(preferred_roles):
        role_tokens = [t for t in re.findall(r"[a-z0-9]+", role.lower()) if len(t) > 1]
        if not role_tokens:
            continue
        overlap = sum(1 for t in role_tokens if t in title_low) / len(role_tokens)
        bonus = max(0.0, 10.0 - rank_idx * 2.0)
        role_score = max(role_score, min(100.0, overlap * 95.0 + (bonus if overlap >= 0.5 else 0.0)))

    # Semantic / responsibilities similarity
    semantic_sim = cosine_tfidf_similarity(resume_raw_text or " ".join(candidate_skills), full_job_text)
    semantic_score = min(100.0, round(semantic_sim * 180.0, 1))

    # Experience & fresher eligibility
    min_req_years, is_fresher = extract_required_experience_years(
        f"{job_experience_required or ''} {full_job_text}"
    )
    exp_eligible = True
    exp_note = "Experience requirement compatible."
    if min_req_years is None:
        exp_score = 85.0
    elif candidate_experience_years >= min_req_years:
        exp_score = 100.0
        exp_note = f"Candidate ({candidate_experience_years} yrs) meets {min_req_years}+ yrs requirement."
    elif (min_req_years - candidate_experience_years) <= 1.0:
        exp_score = 70.0
        exp_note = f"Close to {min_req_years}+ yrs requirement ({candidate_experience_years} yrs)."
    else:
        exp_score = max(10.0, 100.0 - (min_req_years - candidate_experience_years) * 20.0)
        exp_eligible = False
        exp_note = f"Requires {min_req_years}+ yrs experience; candidate has {candidate_experience_years} yrs."

    if is_fresher and candidate_experience_years <= 2.0:
        exp_score = max(exp_score, 95.0)
        exp_eligible = True
        exp_note = "Fresher / entry-level role aligns with candidate experience."

    # Location & Work Mode
    loc_score, loc_eligible, loc_note = evaluate_location_and_work_mode(
        job_location=job_location,
        job_work_mode=job_work_mode,
        preferred_locations=preferred_locations,
    )

    # Education
    edu_score, edu_eligible, edu_note = evaluate_education_fit(candidate_education, full_job_text)

    # Salary visibility bonus/neutral
    salary_score = 80.0 if job_salary_text else 70.0

    # Weighted 0-100 score
    weighted = (
        0.35 * skills_score
        + 0.20 * role_score
        + 0.15 * semantic_score
        + 0.15 * exp_score
        + 0.10 * loc_score
        + 0.05 * edu_score
    )
    final_score = round(max(0.0, min(100.0, weighted)), 1)

    eligibility_passed = exp_eligible and loc_eligible and edu_eligible
    eligibility_notes_parts = [n for ok, n in [(exp_eligible, exp_note), (loc_eligible, loc_note), (edu_eligible, edu_note)] if not ok]
    eligibility_notes = "; ".join(eligibility_notes_parts) if eligibility_notes_parts else "Meets mandatory eligibility requirements."

    if not eligibility_passed or final_score < 45.0:
        category = MatchCategory.NOT_SUITABLE.value
    elif final_score >= 80.0:
        category = MatchCategory.EXCELLENT.value
    elif final_score >= 65.0:
        category = MatchCategory.GOOD.value
    else:
        category = MatchCategory.PARTIAL.value

    reasons = [
        f"Skills match: {len(matched_skills)}/{len(job_skills)} required skills ({', '.join(matched_skills[:6]) or 'general overlap'}).",
        exp_note,
        loc_note,
        edu_note,
    ]
    if missing_skills:
        reasons.append(f"Missing skills: {', '.join(missing_skills[:6])}.")

    return MatchEvaluation(
        match_score=final_score,
        match_category=category,
        eligibility_passed=eligibility_passed,
        eligibility_notes=eligibility_notes,
        score_breakdown={
            "skills": round(skills_score, 1),
            "role_alignment": round(role_score, 1),
            "semantic": round(semantic_score, 1),
            "experience": round(exp_score, 1),
            "location_work_mode": round(loc_score, 1),
            "education": round(edu_score, 1),
            "salary": round(salary_score, 1),
        },
        match_reasons=reasons,
        missing_skills=missing_skills,
    )
