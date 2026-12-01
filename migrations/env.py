"""Alembic migration environment configured from app.core.config and app.models."""

import os

os.environ.setdefault("DISABLE_SQLALCHEMY_CEXT", "1")

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

import app  # noqa: F401 - sets DISABLE_SQLALCHEMY_CEXT before SQLAlchemy submodules load
from app.core.config import get_settings
from app.core.database import Base
import app.models  # noqa: F401 - ensure all models are registered

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.database_url)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=url.startswith("sqlite"),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=str(connection.engine.url).startswith("sqlite"),
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
