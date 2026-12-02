# JobPilot AI — Complete AI Job Search, Auto Apply & Application Tracking Platform

A production-ready, centralized-database **Python** web platform for AI-powered resume extraction, ordered multi-source job discovery (Primary 6 sources first, then Secondary portals), duplicate application prevention, sequential Auto Apply with live progress, and permanent Application Tracking.

## Navigation & Core Modules
1. **Dashboard (`/dashboard`)** — Real-time KPIs, live Auto Apply status, job breakdowns, and activity feed.
2. **Resume Upload (`/resumes`)** — Multi-resume PDF/DOCX upload, active resume switching, replacement, and PDF hyperlink extraction.
3. **Candidate Profile (`/profile`)** — Accurate extraction (Full Name, Email, Phone, Location, College/University, Graduation Year, Current Job Title, Years of Experience, Skills, Programming Languages, Frameworks, Tools, Spoken Languages, Projects, Certifications) with `"Not Available"` for missing fields and manual editing.
4. **Job Preferences (`/preferences`)** — Persistent 3-step preferences (Locations + Work Modes, AI-Suggested/Custom Roles, Experience Level, Employment Type, Expected Salary, Preferred Skills, 7/14-day Search Window).
5. **Job Search (`/search`)** — Searches the **6 Primary Sources** in exact order (`1. Naukri`, `2. Indeed`, `3. Wellfound`, `4. ZipRecruiter`, `5. LinkedIn`, `6. Official Company Career Websites`) followed by **Secondary Sources** (`Foundit`, `Glassdoor`, `Shine`, `Cutshort`, `Instahyre`, `Hirist`, `Freshersworld`, `Internshala`, Public Feeds), plus Unified Results with AI Match Scores and Direct URL Import.
6. **Auto Apply (`/auto-apply`)** — Sequential one-by-one application runner with explicit user authorization, Pause/Resume/Stop/Retry Failed controls, live progress bar, and Dynamic Missing Information Assistant.
7. **Application Tracker (`/tracker`)** — Permanent tracking across 10 statuses (`Pending`, `In Progress`, `Applied Successfully`, `Requires Manual Action`, `Failed`, `Skipped`, `Already Applied`, `Rejected`, `Interview`, `Offer Received`), search/filter/sort, confirmation references, recruiter notes, and `Already Applied Jobs` view.
8. **Settings (`/settings`)** — AI Provider (`ollama`, `gemini`, `rule_only`), encrypted Gemini API key, Auto Apply permissions, notifications, saved answers, and JSON Database Backup & Restore.

## Quick Start (Local SQLite)
```powershell
cd C:\Users\JEEVINA\.gemini\antigravity\scratch\jobpilot-ai
copy .env.example .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --http h11
```

## Production Database Setup (PostgreSQL + Docker)
Set `DATABASE_URL=postgresql+psycopg://user:password@host:5432/jobpilot` (Render/Railway `postgres://` and `postgresql://` URLs are normalized automatically), `APP_ENV=production`, `SECRET_KEY`, and `ENCRYPTION_KEY`:
```bash
alembic upgrade head
docker compose up --build
```

## Database Backup & Restore
- **In-App User Backup / Restore:** Go to **Settings → Database Backup & Restore** (`GET /api/v1/settings/backup`, `POST /api/v1/settings/restore`).
- **SQLite File Backup:** Stop the app and copy `data/jobpilot.db` (or run `sqlite3 data/jobpilot.db ".backup data/backup.db"`). Restore by replacing `data/jobpilot.db` with the backup file.
- **PostgreSQL Backup & Restore:**
  ```bash
  pg_dump "$DATABASE_URL" > jobpilot_backup.sql
  psql "$DATABASE_URL" < jobpilot_backup.sql
  ```

## Running Tests
```powershell
.\.venv\Scripts\python.exe -m pytest
```
