"""Pytest fixtures providing isolated temporary SQLite databases and FastAPI app instance."""

import os

os.environ.setdefault("DISABLE_SQLALCHEMY_CEXT", "1")

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi import FastAPI
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base, create_db_engine, get_db
from app.main import create_app
import app.models  # noqa: F401
from app.scripts.seed_portals import seed_portal_configs


@pytest.fixture()
def db_session(tmp_path: Path) -> Generator[Session, None, None]:
    """Create a fresh isolated SQLite database for each test."""
    db_file = tmp_path / "test_jobpilot.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = TestingSession()
    try:
        seed_portal_configs(session)
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def fastapi_app(db_session: Session) -> FastAPI:
    """FastAPI app wired to the isolated test database."""
    app = create_app()

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    return app
