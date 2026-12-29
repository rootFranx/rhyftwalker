"""Application configuration.

Every setting comes from an environment variable, or a .env file during local
development. See .env.example at the repository root.
"""
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    """Runtime configuration for the RHYFTWALKER backend."""

    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="RHYFTWALKER_", extra="ignore",
        # An error would otherwise quote every setting, passwords included.
        hide_input_in_errors=True,
    )  # fmt: skip

    app_name: str = "RHYFTWALKER"
    environment: str = Field(default="development")
    #: Required, and without a default: a password everyone knows is no password.
    #: Complete once settings are loaded. Kept out of repr(), so out of logs.
    database_url: str = Field(default="", repr=False, description="SQLAlchemy URL of the PostgreSQL database.")
    #: Goes into database_url if that has no password. Separate, so it can hold any character.
    database_password: SecretStr | None = Field(default=None, repr=False)
    log_level: str = Field(default="INFO")

    # Browsers are only ever sent to 127.0.0.1. They try "localhost" as ::1 first,
    # where another program can listen in our place and be given the session.
    #
    # The address the interface is opened at. A page from anywhere else is
    # refused, so change this only while using a development server:
    # RHYFTWALKER_CORS_ORIGINS='["http://127.0.0.1:5173"]'
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:4173"]
    )
    # Names this API answers to. A web page that points its own name here is refused.
    allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1"])
    # Where sign-in links point.
    public_url: str = "http://127.0.0.1:4173"
    # Serves /docs and /openapi.json, which describe every endpoint.
    api_docs: bool = False

    # Holds the files integrations refer to by name: a Ligolo-ng password, a
    # Chisel log. Mounted read-only in Docker.
    integrations_dir: Path = Field(default=Path("integrations"))
    # Where `rhyftwalker backup` and `upgrade` write.
    backup_dir: Path = Field(default=Path("backups"))

    @model_validator(mode="after")
    def _complete_database_url(self) -> "Settings":
        if not self.database_url:
            raise ValueError("RHYFTWALKER_DATABASE_URL is not set. See .env.example.")
        try:
            url = make_url(self.database_url)
        except (ArgumentError, ValueError):
            # Its own message, and the cause, would quote the address.
            raise ValueError("RHYFTWALKER_DATABASE_URL is not a database address. See .env.example.") from None
        if not url.password:
            password = self.database_password.get_secret_value() if self.database_password else ""
            if not password:
                raise ValueError("RHYFTWALKER_DATABASE_PASSWORD is not set. See .env.example.")
            self.database_url = url.set(password=password).render_as_string(hide_password=False)
        return self


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance.

    Cached because Settings() re-reads the environment on every call; the
    application should see one consistent configuration for its lifetime.
    """
    return Settings()
