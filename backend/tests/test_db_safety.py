"""The test-database guard itself. Pure functions; no database needed."""
import pytest

from tests.db_safety import (
    UnsafeTestDatabaseError,
    assert_safe_database_name,
    require_safe_test_database_url,
)

DEV_URL = "postgresql+psycopg://u:p@postgres:5432/rhyftwalker"


def test_dedicated_test_database_is_accepted() -> None:
    url = "postgresql+psycopg://u:p@postgres-test:5432/rhyftwalker_test"
    assert require_safe_test_database_url(url, DEV_URL) == url


@pytest.mark.parametrize("missing", [None, ""])
def test_missing_url_is_refused_without_fallback(missing) -> None:
    with pytest.raises(UnsafeTestDatabaseError, match="not set"):
        require_safe_test_database_url(missing, DEV_URL)


@pytest.mark.parametrize(
    "url",
    [
        DEV_URL,
        "postgresql+psycopg://other:other@localhost:5432/rhyftwalker",
        "postgresql+psycopg://u:p@postgres:5432/rhyftwalker_test?dbname=rhyftwalker",
    ],
    ids=["identical", "host-alias", "dbname-override"],
)
def test_development_database_is_refused(url) -> None:
    with pytest.raises(UnsafeTestDatabaseError, match="same name"):
        require_safe_test_database_url(url, DEV_URL)


def test_development_database_named_like_a_test_database_is_refused() -> None:
    url = "postgresql+psycopg://u:p@localhost:5432/shared_test"
    with pytest.raises(UnsafeTestDatabaseError, match="same name"):
        require_safe_test_database_url(url, url)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://u:p@localhost:5432/production",
        "postgresql+psycopg://u:p@localhost:5432",
        "sqlite:///rhyftwalker_test",
    ],
    ids=["no-suffix", "no-name", "not-postgres"],
)
def test_other_unsafe_urls_are_refused(url) -> None:
    with pytest.raises(UnsafeTestDatabaseError):
        require_safe_test_database_url(url, DEV_URL)


def test_name_reported_by_the_server_is_checked_too() -> None:
    with pytest.raises(UnsafeTestDatabaseError, match="same name"):
        assert_safe_database_name("rhyftwalker", DEV_URL)
