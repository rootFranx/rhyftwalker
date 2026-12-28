"""Guards that keep destructive test fixtures off the development database.

The db_engine fixture creates and drops every table, so it may only ever
run against a dedicated database. It is configured by
RHYFTWALKER_TEST_DATABASE_URL, with no default and no fallback to
RHYFTWALKER_DATABASE_URL.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

TEST_DATABASE_SUFFIX = "_test"


class UnsafeTestDatabaseError(RuntimeError):
    """The configured test database is missing or not safe to destroy."""


class DatabaseTestSettings(BaseSettings):
    """Same sources and prefix as app.core.config.Settings."""

    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="RHYFTWALKER_", extra="ignore"
    )

    test_database_url: str | None = None


def _database_name(url: URL) -> str | None:
    # A ?dbname= query parameter overrides the path when psycopg connects.
    override = url.query.get("dbname")
    if override is not None:
        return override if isinstance(override, str) else override[-1]
    return url.database


def assert_safe_database_name(name: str | None, dev_url: str) -> None:
    """Compare names only, never hosts: localhost, 127.0.0.1 and postgres
    can all be the same server, so a differing host proves nothing."""
    dev_name = _database_name(make_url(dev_url))
    if not name or not dev_name:
        raise UnsafeTestDatabaseError(
            "Both the test and development database URLs must name a database explicitly."
        )
    if name == dev_name:
        raise UnsafeTestDatabaseError(
            f"Refusing to run: test database {name!r} has the same name as the "
            "development database (RHYFTWALKER_DATABASE_URL)."
        )
    if not name.endswith(TEST_DATABASE_SUFFIX):
        raise UnsafeTestDatabaseError(
            f"Refusing to run: test database {name!r} must have a name ending in "
            f"{TEST_DATABASE_SUFFIX!r}."
        )


def require_safe_test_database_url(test_url: str | None, dev_url: str) -> str:
    """Return test_url if it is safe to destroy, otherwise raise."""
    if not test_url:
        raise UnsafeTestDatabaseError(
            "RHYFTWALKER_TEST_DATABASE_URL is not set. Database tests never fall back "
            "to RHYFTWALKER_DATABASE_URL; see the README."
        )
    url = make_url(test_url)
    if url.get_backend_name() != "postgresql":
        raise UnsafeTestDatabaseError("RHYFTWALKER_TEST_DATABASE_URL must be a PostgreSQL URL.")
    assert_safe_database_name(_database_name(url), dev_url)
    return test_url
