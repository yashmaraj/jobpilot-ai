# JobPilot AI — Automated Job Search & Application Agent (Python)

A multi-user AI-powered job search, resume parsing, intelligent matching, form autofill, missing-information assistant, and application tracking platform built in **100% Python**.

## Architecture & Tech Stack
- **Backend & Web UI:** FastAPI + Jinja2 + Tailwind CSS (zero Node.js required)
- **Database:** SQLAlchemy 2.0 + Alembic (SQLite local default; PostgreSQL production ready)
- **AI / NLP:** Local **Ollama** (`llama3.1:8b`), optional **Google Gemini API** (`gemini-2.5-pro`), plus pure-Python grounded NLP & TF-IDF fallback
- **Automation:** Official ATS APIs (Greenhouse, Lever, Ashby, SmartRecruiters), Schema.org JSON-LD company career crawler, Remotive public API, and compliant Playwright/HTTP form autofill (never bypasses CAPTCHA, OTP, or login walls)
- **Security:** PBKDF2-HMAC-SHA256 password hashing, HS256 JWT / HTTP-only cookie sessions, encrypted sensitive candidate answers (`etm1$` / Fernet), per-user file and DB isolation, immutable audit logs

## Quick Start (Windows / Linux / macOS)

```powershell
cd C:\Users\JEEVINA\.gemini\antigravity\scratch\jobpilot-ai
copy .env.example .env
# Optional: set LLM_PROVIDER=gemini and GEMINI_API_KEY=... in .env (never commit .env)

# Apply migrations
$env:DISABLE_SQLALCHEMY_CEXT="1"
.\.venv\Scripts\python.exe -m alembic upgrade head

# Start server
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000` for the SaaS Web UI or `http://127.0.0.1:8000/docs` for OpenAPI Swagger docs.

### Optional: Live Browser Autofill (Playwright)
```powershell
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
```

### Docker Compose Deployment (PostgreSQL + Ollama + App)
```bash
docker compose up --build
```

## Running Tests
```powershell
.\.venv\Scripts\python.exe -m pytest
```
