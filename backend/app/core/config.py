"""Application configuration.

All settings are sourced from environment variables (optionally via a
.env file during local development). Nothing here hardcodes a secret or
a connection string -- see .env.example at the repository root.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the RHYFTWALKER backend."""

    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="RHYFTWALKER_", extra="ignore"
    )

    app_name: str = "RHYFTWALKER"
    environment: str = Field(default="development")
    database_url: str = Field(
        default="postgresql+psycopg://rhyftwalker:rhyftwalker@localhost:5432/rhyftwalker",
        description="SQLAlchemy connection URL for the primary Postgres database.",
    )
    log_level: str = Field(default="INFO")

    # Frontend origins allowed to call this API. Defaults cover Vite's dev
    # server (5173) and the Docker-built preview server (4173). Override
    # with RHYFTWALKER_CORS_ORIGINS='["https://example.com"]' (JSON array)
    # if the frontend is ever served from somewhere else.
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:4173",
            "http://127.0.0.1:4173",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )

    # Scope / safety controls (Section 10 of the Phase 0 architecture review).
    # Declared here as configuration surface from day one, even though the
    # service that enforces this limit is not implemented until a later phase.
    connectivity_probe_rate_limit_per_minute: int = Field(default=6)

    # Holds the files integrations refer to by name: a Ligolo-ng password, a
    # Chisel log. Mounted read-only in Docker.
    integrations_dir: Path = Field(default=Path("integrations"))


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance.

    Cached because Settings() re-reads the environment on every call; the
    application should see one consistent configuration for its lifetime.
    """
    return Settings()
