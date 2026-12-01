"""Hybrid AI + deterministic NLP resume parser and suitable-role discovery engine."""

import re
from datetime import datetime
from typing import Any

from app.ai.llm_client import LLMConfig, generate_json_with_llm

SKILL_CANONICAL_MAP: dict[str, str] = {
    "python": "Python",
    "fastapi": "FastAPI",
    "django": "Django",
    "flask": "Flask",
    "sql": "SQL",
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "mysql": "MySQL",
    "sqlite": "SQLite",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "pytorch": "PyTorch",
    "tensorflow": "TensorFlow",
    "keras": "Keras",
    "scikit-learn": "Scikit-learn",
    "sklearn": "Scikit-learn",
    "pandas": "Pandas",
    "numpy": "NumPy",
    "scipy": "SciPy",
    "matplotlib": "Matplotlib",
    "seaborn": "Seaborn",
    "plotly": "Plotly",
    "machine learning": "Machine Learning",
    "deep learning": "Deep Learning",
    "nlp": "NLP",
    "natural language processing": "NLP",
    "computer vision": "Computer Vision",
    "opencv": "OpenCV",
    "langchain": "LangChain",
    "llm": "LLM",
    "llms": "LLM",
    "rag": "RAG",
    "transformers": "Transformers",
    "huggingface": "Hugging Face",
    "hugging face": "Hugging Face",
    "ollama": "Ollama",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "aws": "AWS",
    "gcp": "GCP",
    "azure": "Azure",
    "git": "Git",
    "github": "GitHub",
    "linux": "Linux",
    "rest api": "REST API",
    "restful": "REST API",
    "graphql": "GraphQL",
    "playwright": "Playwright",
    "selenium": "Selenium",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "react": "React",
    "next.js": "Next.js",
    "html": "HTML",
    "css": "CSS",
    "tailwind": "Tailwind CSS",
    "java": "Java",
    "c++": "C++",
    "spark": "Apache Spark",
    "pyspark": "PySpark",
    "airflow": "Apache Airflow",
    "power bi": "Power BI",
    "tableau": "Tableau",
    "excel": "Excel",
    "streamlit": "Streamlit",
    "data analysis": "Data Analysis",
    "data science": "Data Science",
    "statistics": "Statistics",
    "ci/cd": "CI/CD",
}

ROLE_SKILL_RULES: list[tuple[str, set[str], int]] = [
    ("AI/ML Engineer", {"Python", "Machine Learning", "PyTorch", "TensorFlow", "Deep Learning", "LLM", "NLP", "RAG", "LangChain"}, 2),
    ("Machine Learning Engineer", {"Python", "Machine Learning", "Scikit-learn", "PyTorch", "TensorFlow", "Deep Learning"}, 2),
    ("NLP / LLM Engineer", {"Python", "NLP", "LLM", "Transformers", "LangChain", "RAG", "Hugging Face"}, 2),
    ("Data Scientist", {"Python", "Machine Learning", "Pandas", "NumPy", "Scikit-learn", "Statistics", "Data Science"}, 2),
    ("Data Analyst", {"SQL", "Pandas", "Excel", "Power BI", "Tableau", "Data Analysis", "Matplotlib"}, 2),
    ("Python Developer", {"Python", "FastAPI", "Django", "Flask", "SQL", "REST API"}, 2),
    ("Backend Developer", {"FastAPI", "Django", "Flask", "PostgreSQL", "SQL", "Docker", "REST API"}, 2),
    ("Software Developer", {"Python", "Java", "C++", "JavaScript", "TypeScript", "Git", "SQL"}, 2),
    ("Full-Stack Developer", {"React", "Next.js", "JavaScript", "TypeScript", "FastAPI", "Django", "SQL"}, 3),
    ("MLOps / AI Automation Engineer", {"Docker", "Kubernetes", "AWS", "CI/CD", "Playwright", "Python", "FastAPI"}, 3),
    ("Junior AI Developer", {"Python", "Machine Learning", "LLM", "FastAPI", "LangChain"}, 2),
    ("Technical Analyst", {"SQL", "Python", "Data Analysis", "REST API", "Excel"}, 2),
]

SECTION_HEADERS: dict[str, tuple[str, ...]] = {
    "summary": ("summary", "profile", "objective", "about me", "career objective"),
    "skills": ("skills", "technical skills", "core competencies", "technologies", "tech stack"),
    "experience": ("experience", "work experience", "employment", "professional experience", "internships"),
    "projects": ("projects", "key projects", "academic projects", "personal projects"),
    "education": ("education", "academic background", "qualifications"),
    "certifications": ("certifications", "certificates", "licenses", "awards"),
}


def _extract_email(text: str) -> str | None:
    match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    return match.group(0) if match else None


def _extract_phone(text: str) -> str | None:
    match = re.search(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3,5}\)?[\s.-]?)?\d{3,5}[\s.-]?\d{4,5}", text)
    if not match:
        return None
    candidate = match.group(0).strip()
    digits = re.sub(r"\D", "", candidate)
    return candidate if 8 <= len(digits) <= 15 else None


def _extract_links(text: str) -> dict[str, str]:
    links: dict[str, str] = {}
    for url in re.findall(r"https?://[^\s,)>\]\"']+|(?:linkedin\.com/in/|github\.com/)[^\s,)>\]\"']+", text, flags=re.I):
        normalized = url if url.lower().startswith("http") else f"https://{url}"
        low = normalized.lower()
        if "linkedin.com" in low and "linkedin" not in links:
            links["linkedin"] = normalized
        elif "github.com" in low and "github" not in links:
            links["github"] = normalized
        elif "portfolio" not in links:
            links["portfolio"] = normalized
    return links


def _extract_name(lines: list[str], email: str | None) -> str | None:
    for line in lines[:6]:
        clean = line.strip(" |-•\t")
        if not clean or len(clean) > 60:
            continue
        if "@" in clean or "http" in clean.lower() or any(ch.isdigit() for ch in clean):
            continue
        low = clean.lower()
        if any(h in low for headers in SECTION_HEADERS.values() for h in headers):
            continue
        words = clean.split()
        if 1 <= len(words) <= 5 and all(re.match(r"^[A-Za-z.'-]+$", w) for w in words):
            return clean
    if email:
        local = email.split("@", 1)[0].replace(".", " ").replace("_", " ").strip()
        if local:
            return local.title()
    return None


def _extract_location(text: str) -> str | None:
    loc_match = re.search(
        r"(?:Location|Address|Based in)\s*[:\-]\s*([A-Za-z\s,.-]{2,60})",
        text,
        flags=re.IGNORECASE,
    )
    if loc_match:
        return loc_match.group(1).strip().splitlines()[0].strip()

    known_cities = [
        "Chennai", "Coimbatore", "Bangalore", "Bengaluru", "Hyderabad",
        "Mumbai", "Pune", "Delhi", "Noida", "Gurgaon", "Kolkata", "Kochi",
        "San Francisco", "New York", "Seattle", "Austin", "London", "Remote",
    ]
    for city in known_cities:
        if re.search(rf"\b{re.escape(city)}\b", text, flags=re.IGNORECASE):
            return city
    return None


def _split_sections(lines: list[str]) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        normalized_header = re.sub(r"[:\-_|]+$", "", line).strip().lower()
        matched_section = None
        if len(normalized_header.split()) <= 4:
            for sec_name, aliases in SECTION_HEADERS.items():
                if normalized_header in aliases:
                    matched_section = sec_name
                    break
        if matched_section:
            current = matched_section
            sections.setdefault(current, [])
        else:
            sections.setdefault(current, []).append(line)
    return sections


def _extract_skills(text: str) -> list[str]:
    low = text.lower()
    found: list[str] = []
    seen: set[str] = set()
    for alias, canonical in SKILL_CANONICAL_MAP.items():
        pattern = rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])"
        if re.search(pattern, low) and canonical not in seen:
            seen.add(canonical)
            found.append(canonical)
    return found


def _estimate_experience_years(text: str, experience_lines: list[str]) -> float:
    explicit = re.search(r"(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?experience", text, re.I)
    if explicit:
        return round(min(float(explicit.group(1)), 45.0), 1)

    current_year = datetime.now().year
    year_ranges = re.findall(
        r"\b(20\d{2}|19\d{2})\s*[-–—to]+\s*(20\d{2}|19\d{2}|present|current)\b",
        "\n".join(experience_lines) if experience_lines else text,
        flags=re.IGNORECASE,
    )
    total_years = 0.0
    for start_str, end_str in year_ranges:
        start = int(start_str)
        end = current_year if end_str.lower() in {"present", "current"} else int(end_str)
        if 1980 <= start <= end <= current_year + 1:
            total_years += max(0.5, float(end - start))
    return round(min(total_years, 45.0), 1)


def _parse_education(lines: list[str]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    degree_pattern = re.compile(
        r"\b(B\.?Tech|M\.?Tech|B\.?E\.?|M\.?E\.?|B\.?Sc|M\.?Sc|BCA|MCA|MBA|Ph\.?D|Bachelor|Master|Diploma)\b",
        re.I,
    )
    for line in lines:
        if degree_pattern.search(line) or re.search(r"university|institute|college|school", line, re.I):
            year_match = re.search(r"\b(19\d{2}|20\d{2})\b", line)
            items.append(
                {
                    "degree": line,
                    "institution": "",
                    "year": year_match.group(1) if year_match else "",
                }
            )
    return items[:6]


def _parse_experience(lines: list[str]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    date_re = re.compile(r"\b(20\d{2}|19\d{2})\s*[-–—to]+\s*(20\d{2}|present|current)\b", re.I)
    for line in lines:
        is_bullet = line.startswith(("•", "-", "*", "–"))
        if not is_bullet and (date_re.search(line) or " | " in line or " at " in line.lower()):
            if current:
                entries.append(current)
            parts = [p.strip() for p in re.split(r"\s+\|\s+|\s+at\s+|\s+-\s+", line, maxsplit=2)]
            current = {
                "title": parts[0] if parts else line,
                "company": parts[1] if len(parts) > 1 else "",
                "duration": date_re.search(line).group(0) if date_re.search(line) else (parts[2] if len(parts) > 2 else ""),
                "highlights": [],
            }
        elif current:
            current["highlights"].append(line.lstrip("•-*– ").strip())
        else:
            current = {"title": line, "company": "", "duration": "", "highlights": []}
    if current:
        entries.append(current)
    return entries[:10]


def _parse_projects(lines: list[str]) -> list[dict[str, Any]]:
    projects: list[dict[str, Any]] = []
    for line in lines:
        clean = line.lstrip("•-*– ").strip()
        if not clean:
            continue
        if ":" in clean and len(clean.split(":", 1)[0]) <= 60:
            name, desc = clean.split(":", 1)
            projects.append({"name": name.strip(), "description": desc.strip()})
        elif projects and len(clean) > 40 and not clean[0].isupper():
            projects[-1]["description"] = f"{projects[-1]['description']} {clean}".strip()
        else:
            projects.append({"name": clean[:80], "description": clean})
    return projects[:8]


def suggest_roles_from_skills(skills: list[str], raw_text: str = "") -> list[str]:
    """Discover suitable job roles from extracted skills & resume context."""
    skill_set = set(skills)
    scored: list[tuple[int, str]] = []
    for role, required, min_hits in ROLE_SKILL_RULES:
        hits = len(skill_set.intersection(required))
        if hits >= min_hits:
            scored.append((hits, role))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    roles = [role for _, role in scored]

    low = raw_text.lower()
    if "intern" in low or "fresher" in low or "entry level" in low:
        if "Junior AI Developer" not in roles and "Python" in skill_set:
            roles.append("Junior AI Developer")

    if not roles:
        roles = ["Software Developer", "Technical Analyst"]
    return roles[:8]


def parse_resume_deterministic(raw_text: str) -> dict[str, Any]:
    """Extract structured candidate profile strictly from resume text without fabrication."""
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    sections = _split_sections(lines)

    email = _extract_email(raw_text)
    phone = _extract_phone(raw_text)
    links = _extract_links(raw_text)
    full_name = _extract_name(lines, email)
    location = _extract_location(raw_text)
    skills = _extract_skills(raw_text)

    exp_lines = sections.get("experience", [])
    edu_lines = sections.get("education", [])
    proj_lines = sections.get("projects", [])
    cert_lines = [ln.lstrip("•-*– ").strip() for ln in sections.get("certifications", [])]
    summary_lines = sections.get("summary", [])

    experience = _parse_experience(exp_lines)
    education = _parse_education(edu_lines if edu_lines else lines)
    projects = _parse_projects(proj_lines)
    total_years = _estimate_experience_years(raw_text, exp_lines)
    suggested_roles = suggest_roles_from_skills(skills, raw_text)

    headline = suggested_roles[0] if suggested_roles else None
    summary = " ".join(summary_lines[:4]).strip() if summary_lines else (lines[1] if len(lines) > 1 and lines[1] != full_name else "")

    return {
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "location": location,
        "headline": headline,
        "summary": summary[:1000] if summary else None,
        "total_experience_years": total_years,
        "education": education,
        "experience": experience,
        "projects": projects,
        "skills": skills,
        "certifications": cert_lines[:10],
        "links": links,
        "suggested_roles": suggested_roles,
    }


def parse_resume_with_ai(raw_text: str, llm_config: LLMConfig) -> tuple[dict[str, Any], str]:
    """Parse resume using configured LLM (Ollama/Gemini) merged with grounded NLP validation."""
    deterministic = parse_resume_deterministic(raw_text)
    if not raw_text.strip() or llm_config.provider == "rule_only":
        return deterministic, "rule_based"

    system_prompt = (
        "You are an accurate ATS resume parser. Extract ONLY facts explicitly present in the resume text. "
        "Never fabricate skills, jobs, degrees, or contact info. Return valid JSON with keys: "
        "full_name, email, phone, location, headline, summary, total_experience_years (number), "
        "education (list of {degree, institution, year}), "
        "experience (list of {title, company, duration, highlights}), "
        "projects (list of {name, description}), skills (list of strings), "
        "certifications (list of strings), links ({linkedin, github, portfolio}), "
        "suggested_roles (list of suitable job titles matching the candidate's actual skills)."
    )
    llm_result = generate_json_with_llm(
        system_prompt=system_prompt,
        user_prompt=f"Resume text:\n{raw_text[:12000]}",
        config=llm_config,
    )
    if not llm_result:
        return deterministic, "rule_based_fallback"

    # Grounded merge: keep LLM richness while preventing hallucinated skills not grounded in text
    low_text = raw_text.lower()
    llm_skills = [
        str(s).strip()
        for s in (llm_result.get("skills") or [])
        if isinstance(s, str) and s.strip() and s.strip().lower() in low_text
    ]
    merged_skills = list(dict.fromkeys([*deterministic["skills"], *llm_skills]))
    suggested_roles = [
        str(r).strip()
        for r in (llm_result.get("suggested_roles") or [])
        if isinstance(r, str) and r.strip()
    ]
    for role in deterministic["suggested_roles"]:
        if role not in suggested_roles:
            suggested_roles.append(role)

    merged = {
        "full_name": llm_result.get("full_name") or deterministic["full_name"],
        "email": llm_result.get("email") or deterministic["email"],
        "phone": llm_result.get("phone") or deterministic["phone"],
        "location": llm_result.get("location") or deterministic["location"],
        "headline": llm_result.get("headline") or deterministic["headline"],
        "summary": llm_result.get("summary") or deterministic["summary"],
        "total_experience_years": float(
            llm_result.get("total_experience_years")
            if isinstance(llm_result.get("total_experience_years"), (int, float))
            else deterministic["total_experience_years"]
        ),
        "education": llm_result.get("education") or deterministic["education"],
        "experience": llm_result.get("experience") or deterministic["experience"],
        "projects": llm_result.get("projects") or deterministic["projects"],
        "skills": merged_skills,
        "certifications": llm_result.get("certifications") or deterministic["certifications"],
        "links": {**deterministic["links"], **(llm_result.get("links") or {})},
        "suggested_roles": suggested_roles[:10],
    }
    return merged, f"llm:{llm_config.provider}"
