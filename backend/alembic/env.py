"""Alembic environment. The database URL comes from the application settings,
unless the caller names another database (see app.maintenance)."""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool

from app.core.config import get_settings
from app.core.engine import build_engine
from app.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_migrations_online() -> None:
    url = config.attributes.get("database_url") or get_settings().database_url
    engine = build_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        # One transaction for every pending migration: all of them, or none.
        with context.begin_transaction():
            # Give up rather than wait behind something that never finishes.
            connection.exec_driver_sql("SET LOCAL lock_timeout = '30s'")
            context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("Offline mode is not supported: migrations read existing rows.")
run_migrations_online()
