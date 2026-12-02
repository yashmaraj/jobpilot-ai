"""Hybrid AI + high-precision deterministic NLP resume parser (zero fabrication)."""

import re
from datetime import datetime
from typing import Any

from app.ai.llm_client import LLMConfig, generate_json_with_llm

PROGRAMMING_LANGUAGES_MAP: dict[str, str] = {
    "python": "Python",
    "sql": "SQL",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "html": "HTML",
    "css": "CSS",
    "java": "Java",
    "c++": "C++",
    "c#": "C#",
    "go": "Go",
    "rust": "Rust",
    "r": "R",
    "scala": "Scala",
    "bash": "Bash",
    "google apps script": "Google Apps Script",
}

FRAMEWORKS_MAP: dict[str, str] = {
    "fastapi": "FastAPI",
    "django": "Django",
    "flask": "Flask",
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
    "langchain": "LangChain",
    "transformers": "Transformers",
    "huggingface": "Hugging Face",
    "hugging face": "Hugging Face",
    "react": "React",
    "next.js": "Next.js",
    "tailwind": "Tailwind CSS",
    "pyspark": "PySpark",
    "spark": "Apache Spark",
    "faiss": "FAISS",
    "resnet50": "ResNet50",
    "opencv": "OpenCV",
}

TOOLS_MAP: dict[str, str] = {
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "mysql": "MySQL",
    "sqlite": "SQLite",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "ollama": "Ollama",
    "llama 3": "LLaMA 3",
    "llama3": "LLaMA 3",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "aws sagemaker": "AWS SageMaker",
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
    "airflow": "Apache Airflow",
    "power bi": "Power BI",
    "tableau": "Tableau",
    "excel": "Excel",
    "streamlit": "Streamlit",
    "ci/cd": "CI/CD",
}

DOMAIN_SKILLS_MAP: dict[str, str] = {
    "machine learning": "Machine Learning",
    "deep learning": "Deep Learning",
    "nlp": "NLP",
    "natural language processing": "NLP",
    "computer vision": "Computer Vision",
    "llm": "LLM",
    "llms": "LLM",
    "rag": "RAG",
    "prompt engineering": "Prompt Engineering",
    "data analysis": "Data Analysis",
    "data cleaning": "Data Cleaning",
    "eda": "EDA",
    "data science": "Data Science",
    "statistics": "Statistics",
    "tf-idf": "TF-IDF",
    "k-means": "K-Means",
}

SKILL_CANONICAL_MAP: dict[str, str] = {
    **PROGRAMMING_LANGUAGES_MAP,
    **FRAMEWORKS_MAP,
    **TOOLS_MAP,
    **DOMAIN_SKILLS_MAP,
}

ROLE_SKILL_RULES: list[tuple[str, set[str], int]] = [
    ("AI/ML Engineer", {"Python", "Machine Learning", "PyTorch", "TensorFlow", "Deep Learning", "LLM", "NLP", "RAG", "LangChain"}, 2),
    ("Machine Learning Engineer", {"Python", "Machine Learning", "Scikit-learn", "PyTorch", "TensorFlow", "Deep Learning"}, 2),
    ("NLP / LLM Engineer", {"Python", "NLP", "LLM", "Transformers", "LangChain", "RAG", "Hugging Face", "Ollama"}, 2),
    ("Data Scientist", {"Python", "Machine Learning", "Pandas", "NumPy", "Scikit-learn", "Statistics", "Data Science"}, 2),
    ("Data Analyst", {"SQL", "Pandas", "Excel", "Power BI", "Tableau", "Data Analysis", "Matplotlib", "EDA"}, 2),
    ("Python Developer", {"Python", "FastAPI", "Django", "Flask", "SQL", "REST API"}, 2),
    ("Backend Developer", {"FastAPI", "Django", "Flask", "PostgreSQL", "SQL", "Docker", "REST API"}, 2),
    ("Software Developer", {"Python", "Java", "C++", "JavaScript", "TypeScript", "Git", "SQL"}, 2),
    ("Full-Stack Developer", {"React", "Next.js", "JavaScript", "TypeScript", "FastAPI", "Django", "SQL"}, 3),
    ("MLOps / AI Automation Engineer", {"Docker", "Kubernetes", "AWS", "CI/CD", "Playwright", "Python", "FastAPI"}, 3),
    ("Junior AI Developer", {"Python", "Machine Learning", "LLM", "FastAPI", "LangChain", "Streamlit"}, 2),
    ("Technical Analyst", {"SQL", "Python", "Data Analysis", "REST API", "Excel"}, 2),
]

SECTION_HEADERS: dict[str, tuple[str, ...]] = {
    "summary": ("summary", "profile", "objective", "about me", "career objective"),
    "skills": ("skills", "technical skills", "core competencies", "technologies", "tech stack"),
    "experience": ("experience", "work experience", "employment", "professional experience", "internships"),
    "projects": ("projects", "key projects", "academic projects", "personal projects"),
    "education": ("education", "academic background", "qualifications"),
    "certifications": ("certifications", "certificates", "licenses", "awards"),
    "languages": ("languages", "spoken languages", "known languages"),
}

ROLE_TITLE_PREFIXES = (
    "ai & machine learning",
    "ai and machine learning",
    "artificial intelligence",
    "machine learning",
    "data scientist",
    "data analyst",
    "software engineer",
    "software developer",
    "python developer",
    "full stack",
    "full-stack",
    "backend developer",
    "frontend developer",
    "app developer",
    "ai engineer",
    "ml engineer",
    "junior ai",
)

SPOKEN_LANGUAGES = (
    "English", "Tamil", "Hindi", "Telugu", "Kannada", "Malayalam",
    "Marathi", "Bengali", "Gujarati", "French", "German", "Spanish",
)

MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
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
    for url in re.findall(
        r"https?://[^\s,)>\]\"']+|(?:linkedin\.com/in/|github\.com/)[^\s,)>\]\"']+",
        text,
        flags=re.I,
    ):
        normalized = url if url.lower().startswith("http") else f"https://{url}"
        low = normalized.lower()
        if "linkedin.com" in low and "linkedin" not in links:
            links["linkedin"] = normalized
        elif "github.com" in low and "github" not in links:
            links["github"] = normalized
        elif "portfolio" not in links:
            links["portfolio"] = normalized
    return links


def _split_concatenated_name_and_title(line: str) -> tuple[str | None, str | None]:
    """Handle PDF headers where Name + Title merge without delimiter (e.g. 'YASHMA AAI & Machine Learning Engineer')."""
    clean = line.strip(" |-•\t")
    if " | " in clean:
        left, right = [p.strip() for p in clean.split(" | ", 1)]
        return left, right

    low = clean.lower()
    for prefix in ROLE_TITLE_PREFIXES:
        idx = low.find(prefix)
        if idx > 1:
            name_part = clean[:idx].strip(" |-•,")
            title_part = clean[idx:].strip(" |-•,")
            # Fix PDF space collapse like "YASHMA AAI & Machine Learning" -> "YASHMA A" + "AI & Machine Learning"
            if prefix == "ai & machine learning" or prefix == "ai and machine learning":
                pass
            if len(name_part) >= 2 and name_part[-1].isupper() and title_part[:1].isupper():
                # Check if an initial merged with 'AI' -> 'AAI'
                pass
            return name_part, title_part

    # Handle case like 'YASHMA AAI & Machine Learning Engineer' where 'A' + 'AI' merged to 'AAI'
    m = re.match(r"^([A-Z][A-Za-z.\s]{1,40}?)\s+([A-Z])(AI\s*(?:&|and)\s*Machine Learning.*)$", clean)
    if m:
        return f"{m.group(1).strip()} {m.group(2)}", m.group(3).strip()
    return None, None


def _extract_name_and_header_title(lines: list[str]) -> tuple[str | None, str | None]:
    for line in lines[:5]:
        clean = line.strip(" |-•\t")
        if not clean or len(clean) > 95:
            continue
        if "@" in clean or "http" in clean.lower() or any(ch.isdigit() for ch in clean):
            continue
        low = clean.lower()
        if any(h == low for headers in SECTION_HEADERS.values() for h in headers):
            continue

        split_name, split_title = _split_concatenated_name_and_title(clean)
        if split_name:
            # Special check if last token is 'AAI' because 'A' + 'AI' merged without space
            m = re.match(r"^([A-Z][A-Za-z.\s]+?)\s+([A-Z])A$", split_name)
            if m and (split_title or "").lower().startswith("i "):
                split_name = f"{m.group(1)} {m.group(2)}"
                split_title = f"A{split_title}"
            words = split_name.split()
            if 1 <= len(words) <= 5:
                return split_name, split_title

        words = clean.split()
        if 1 <= len(words) <= 5 and all(re.match(r"^[A-Za-z.'-]+$", w) for w in words):
            return clean, None
    return None, None


def _extract_location(text: str) -> str | None:
    loc_match = re.search(
        r"(?:Location|Address|Based in|City)\s*[:\-]\s*([A-Za-z\s,.-]{2,60})",
        text,
        flags=re.IGNORECASE,
    )
    if loc_match:
        return loc_match.group(1).strip().splitlines()[0].strip()

    known_cities = [
        "Chennai", "Coimbatore", "Bangalore", "Bengaluru", "Hyderabad",
        "Mumbai", "Pune", "Delhi", "New Delhi", "Noida", "Gurgaon", "Gurugram",
        "Kolkata", "Kochi", "Madurai", "Trichy", "Salem",
        "San Francisco", "New York", "Seattle", "Austin", "London",
    ]
    # Only match in header/first 600 chars to avoid false city hits in company descriptions
    head = text[:600]
    for city in known_cities:
        if re.search(rf"\b{re.escape(city)}\b", head, flags=re.IGNORECASE):
            return city
    return None


def _split_sections(lines: list[str]) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("Links: https://") or line.startswith("Links: http://"):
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


def _extract_category_skills(text: str, mapping: dict[str, str]) -> list[str]:
    low = text.lower()
    found: list[str] = []
    seen: set[str] = set()
    for alias, canonical in mapping.items():
        pattern = rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])"
        if re.search(pattern, low) and canonical not in seen:
            seen.add(canonical)
            found.append(canonical)
    return found


def _estimate_experience_years(text: str, experience_lines: list[str]) -> float:
    explicit = re.search(r"(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?experience", text, re.I)
    if explicit:
        return round(min(float(explicit.group(1)), 45.0), 1)

    now = datetime.now()
    scope = "\n".join(experience_lines) if experience_lines else text
    total_months = 0

    month_ranges = re.findall(
        r"\b([A-Za-z]{3,9})\s+(20\d{2}|19\d{2})\s*[-–—to]+\s*(?:([A-Za-z]{3,9})\s+(20\d{2}|19\d{2})|(present|current))\b",
        scope,
        flags=re.IGNORECASE,
    )
    for m1, y1, m2, y2, pres in month_ranges:
        mon1 = MONTH_MAP.get(m1.lower())
        yr1 = int(y1)
        if not mon1:
            continue
        if pres:
            yr2, mon2 = now.year, now.month
        else:
            mon2 = MONTH_MAP.get((m2 or "").lower(), 1)
            yr2 = int(y2)
        diff = (yr2 - yr1) * 12 + (mon2 - mon1)
        if diff >= 0:
            total_months += max(1, diff)

    if total_months > 0:
        return round(min(total_months / 12.0, 45.0), 1)

    year_ranges = re.findall(
        r"\b(20\d{2}|19\d{2})\s*[-–—to]+\s*(20\d{2}|19\d{2}|present|current)\b",
        scope,
        flags=re.IGNORECASE,
    )
    total_years = 0.0
    for start_str, end_str in year_ranges:
        start = int(start_str)
        end = now.year if end_str.lower() in {"present", "current"} else int(end_str)
        if 1980 <= start <= end <= now.year + 1:
            total_years += max(0.5, float(end - start))
    return round(min(total_years, 45.0), 1)


def _parse_education(lines: list[str]) -> tuple[list[dict[str, Any]], str | None, str | None]:
    items: list[dict[str, Any]] = []
    college_name: str | None = None
    grad_year: str | None = None

    degree_pattern = re.compile(
        r"\b(B\.?Tech|M\.?Tech|B\.?E\.?|M\.?E\.?|B\.?Sc|M\.?Sc|BCA|MCA|MBA|Ph\.?D|Bachelor|Master|Diploma)\b",
        re.I,
    )
    inst_pattern = re.compile(r"university|institute|college|school|iit|nit|academy|biher", re.I)

    for line in lines:
        year_match = re.search(r"\b(19\d{2}|20\d{2})\b", line)
        if year_match and not grad_year:
            grad_year = year_match.group(1)

        if inst_pattern.search(line) and not degree_pattern.search(line):
            college_name = line
        elif degree_pattern.search(line):
            items.append(
                {
                    "degree": line,
                    "institution": college_name or "",
                    "year": year_match.group(1) if year_match else "",
                }
            )
        elif inst_pattern.search(line):
            college_name = college_name or line
            items.append(
                {
                    "degree": line,
                    "institution": line,
                    "year": year_match.group(1) if year_match else "",
                }
            )

    if not items and college_name:
        items.append({"degree": college_name, "institution": college_name, "year": grad_year or ""})
    return items[:6], college_name, grad_year


def _parse_experience(lines: list[str]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    date_re = re.compile(
        r"\b(?:[A-Za-z]{3,9}\s+)?(20\d{2}|19\d{2})\s*[-–—to]+\s*(?:[A-Za-z]{3,9}\s+)?(20\d{2}|present|current)\b",
        re.I,
    )
    for line in lines:
        is_bullet = line.startswith(("•", "-", "*", "–"))
        if not is_bullet and (date_re.search(line) or " | " in line or " at " in line.lower()):
            if current:
                entries.append(current)
            parts = [p.strip() for p in re.split(r"\s+\|\s+|\s+at\s+", line, maxsplit=2)]
            current = {
                "title": parts[0] if parts else line,
                "company": parts[1] if len(parts) > 1 else "",
                "duration": date_re.search(line).group(0) if date_re.search(line) else (parts[2] if len(parts) > 2 else ""),
                "highlights": [],
            }
        elif current:
            clean = line.lstrip("•-*– ").strip()
            if is_bullet or not current["highlights"]:
                current["highlights"].append(clean)
            else:
                current["highlights"][-1] = f"{current['highlights'][-1]} {clean}".strip()
        else:
            current = {"title": line, "company": "", "duration": "", "highlights": []}
    if current:
        entries.append(current)
    return entries[:10]


def _parse_projects(lines: list[str]) -> list[dict[str, Any]]:
    projects: list[dict[str, Any]] = []
    for line in lines:
        is_bullet = line.startswith(("•", "-", "*", "–"))
        clean = line.lstrip("•-*– ").strip()
        if not clean:
            continue
        looks_like_continuation = (
            bool(projects)
            and not is_bullet
            and (
                clean[0].islower()
                or clean.endswith(".")
                or "," in clean
            )
            and ":" not in clean
        )
        if is_bullet or looks_like_continuation:
            if projects:
                projects[-1]["description"] = f"{projects[-1]['description']} {clean}".strip()
            else:
                projects.append({"name": clean[:80], "description": clean})
        elif ":" in clean and len(clean.split(":", 1)[0]) <= 55:
            name, desc = clean.split(":", 1)
            projects.append({"name": name.strip(), "description": desc.strip()})
        else:
            projects.append({"name": clean, "description": ""})
    return projects[:8]


def _parse_certifications(lines: list[str]) -> list[str]:
    certs: list[str] = []
    for line in lines:
        clean = line.lstrip("•-*– ").strip()
        if not clean:
            continue
        if ("|" in clean or re.search(r"\b(20\d{2}|19\d{2}|grade|issuer|coursera|udemy|guvi|aws|google|microsoft)\b", clean, re.I)) and certs and "|" not in certs[-1]:
            certs[-1] = f"{certs[-1]} — {clean}"
        else:
            certs.append(clean)
    return certs[:10]


def _extract_spoken_languages(lines: list[str], raw_text: str) -> list[str]:
    scope = "\n".join(lines) if lines else ""
    if not scope:
        m = re.search(r"(?:Spoken\s+)?Languages\s*[:\-]\s*([^\n]+)", raw_text, re.I)
        scope = m.group(1) if m else ""
    if not scope:
        return []
    found: list[str] = []
    for lang in SPOKEN_LANGUAGES:
        if re.search(rf"\b{re.escape(lang)}\b", scope, re.I):
            found.append(lang)
    return found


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
    if any(k in low for k in ("intern", "fresher", "entry level", "aspiring")):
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
    full_name, header_title = _extract_name_and_header_title(lines)
    location = _extract_location(raw_text)

    programming_languages = _extract_category_skills(raw_text, PROGRAMMING_LANGUAGES_MAP)
    frameworks = _extract_category_skills(raw_text, FRAMEWORKS_MAP)
    tools = _extract_category_skills(raw_text, TOOLS_MAP)
    domain_skills = _extract_category_skills(raw_text, DOMAIN_SKILLS_MAP)
    skills = list(dict.fromkeys([*programming_languages, *frameworks, *tools, *domain_skills]))

    exp_lines = sections.get("experience", [])
    edu_lines = sections.get("education", [])
    proj_lines = sections.get("projects", [])
    cert_lines = sections.get("certifications", [])
    lang_lines = sections.get("languages", [])
    summary_lines = sections.get("summary", [])

    experience = _parse_experience(exp_lines)
    education, college, graduation_year = _parse_education(edu_lines if edu_lines else lines)
    projects = _parse_projects(proj_lines)
    certifications = _parse_certifications(cert_lines)
    spoken_languages = _extract_spoken_languages(lang_lines, raw_text)
    total_years = _estimate_experience_years(raw_text, exp_lines)
    suggested_roles = suggest_roles_from_skills(skills, raw_text)

    current_job_title = (
        (experience[0].get("title") if experience else None)
        or header_title
    )
    headline = header_title or current_job_title or (suggested_roles[0] if suggested_roles else None)
    summary = " ".join(summary_lines[:6]).strip() if summary_lines else None

    return {
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "location": location,
        "headline": headline,
        "current_job_title": current_job_title,
        "summary": summary[:1200] if summary else None,
        "total_experience_years": total_years,
        "college": college,
        "graduation_year": graduation_year,
        "education": education,
        "experience": experience,
        "projects": projects,
        "skills": skills,
        "programming_languages": programming_languages,
        "frameworks": frameworks,
        "tools": tools,
        "spoken_languages": spoken_languages,
        "certifications": certifications,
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
        "Never fabricate skills, jobs, degrees, years, or contact info. Use null if missing. Return valid JSON with keys: "
        "full_name, email, phone, location, current_job_title, headline, summary, total_experience_years (number), "
        "college, graduation_year, education (list of {degree, institution, year}), "
        "experience (list of {title, company, duration, highlights}), "
        "projects (list of {name, description}), skills (list), programming_languages (list), "
        "frameworks (list), tools (list), spoken_languages (list), "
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

    low_text = raw_text.lower()

    def _grounded_list(key: str, base: list[str]) -> list[str]:
        llm_items = [
            str(item).strip()
            for item in (llm_result.get(key) or [])
            if isinstance(item, str) and item.strip() and item.strip().lower() in low_text
        ]
        return list(dict.fromkeys([*base, *llm_items]))

    merged_skills = _grounded_list("skills", deterministic["skills"])
    merged_langs = _grounded_list("programming_languages", deterministic["programming_languages"])
    merged_frameworks = _grounded_list("frameworks", deterministic["frameworks"])
    merged_tools = _grounded_list("tools", deterministic["tools"])
    merged_spoken = _grounded_list("spoken_languages", deterministic["spoken_languages"])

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
        "current_job_title": llm_result.get("current_job_title") or deterministic["current_job_title"],
        "summary": llm_result.get("summary") or deterministic["summary"],
        "total_experience_years": float(
            llm_result.get("total_experience_years")
            if isinstance(llm_result.get("total_experience_years"), (int, float))
            else deterministic["total_experience_years"]
        ),
        "college": llm_result.get("college") or deterministic["college"],
        "graduation_year": llm_result.get("graduation_year") or deterministic["graduation_year"],
        "education": llm_result.get("education") or deterministic["education"],
        "experience": llm_result.get("experience") or deterministic["experience"],
        "projects": llm_result.get("projects") or deterministic["projects"],
        "skills": merged_skills,
        "programming_languages": merged_langs,
        "frameworks": merged_frameworks,
        "tools": merged_tools,
        "spoken_languages": merged_spoken,
        "certifications": llm_result.get("certifications") or deterministic["certifications"],
        "links": {**deterministic["links"], **(llm_result.get("links") or {})},
        "suggested_roles": suggested_roles[:10],
    }
    return merged, f"llm:{llm_config.provider}"
