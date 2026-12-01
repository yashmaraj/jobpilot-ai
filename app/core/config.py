"""Application configuration powered by Pydantic Settings."""

from functools import lru_cache
from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Central configuration loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "JobPilot AI"
    app_env: str = "development"
    debug: bool = True
    host: str = "127.0.0.1"
    port: int = 8000

    # Security
    secret_key: str = "dev-only-change-this-secret-key-in-production-32chars"
    encryption_key: str = ""
    access_token_expire_minutes: int = 60 * 24  # 24 hours

    # Database (SQLite local default; PostgreSQL supported via DATABASE_URL)
    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'jobpilot.db').as_posix()}"

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Convert postgres:// or postgresql:// PaaS URLs to SQLAlchemy psycopg3 dialect."""
        if isinstance(value, str):
            if value.startswith("postgres://"):
                return "postgresql+psycopg://" + value[len("postgres://") :]
            if value.startswith("postgresql://"):
                return "postgresql+psycopg://" + value[len("postgresql://") :]
        return value

    # Storage
    storage_dir: Path = BASE_DIR / "storage"
    max_resume_size_mb: int = 10

    # AI Providers (Ollama local default, optional Gemini API, or offline rule-based fallback)
    llm_provider: str = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-pro"

    # Automation Safety Defaults
    default_auto_submit: bool = False
    default_min_match_score: int = 65
    default_max_applications_per_day: int = 15

    @property
    def resumes_dir(self) -> Path:
        return self.storage_dir / "resumes"

    @property
    def screenshots_dir(self) -> Path:
        return self.storage_dir / "screenshots"

    def ensure_directories(self) -> None:
        """Create required local storage and sqlite parent directories."""
        self.resumes_dir.mkdir(parents=True, exist_ok=True)
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        if self.database_url.startswith("sqlite:///"):
            db_path_str = self.database_url.replace("sqlite:///", "", 1)
            if db_path_str != ":memory:":
                Path(db_path_str).parent.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
