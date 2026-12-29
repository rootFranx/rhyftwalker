"""Credentials are asked for, never assumed, and neither they nor what was
recorded shows up in errors and logs."""
import logging
import traceback

import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, DataError, IntegrityError, ProgrammingError

from app.core.config import Settings
from app.core.engine import build_engine
from app.core.logging import configure_logging
from app.maintenance.database import MaintenanceError, connect
from tests.db_safety import DatabaseTestSettings

URL = "postgresql+psycopg://someone@db.test:5432/rhyftwalker"
PASSWORD = "p@ss/w:rd%#? 1"


@pytest.fixture
def settings(monkeypatch):
    """Settings from nothing but what is given."""
    for name in ("URL", "PASSWORD"):
        monkeypatch.delenv(f"RHYFTWALKER_DATABASE_{name}", raising=False)
    return lambda **values: Settings(_env_file=None, **values)


@pytest.mark.parametrize(
    ("values", "missing"),
    [
        ({}, "RHYFTWALKER_DATABASE_URL is not set"),
        ({"database_url": URL}, "RHYFTWALKER_DATABASE_PASSWORD is not set"),
        ({"database_url": URL, "database_password": ""}, "RHYFTWALKER_DATABASE_PASSWORD is not set"),
        ({"database_url": f"not an address {PASSWORD}", "database_password": PASSWORD}, "is not a database address"),
    ],
)
def test_a_missing_credential_is_named_and_none_is_shown(settings, values, missing) -> None:
    with pytest.raises(ValidationError, match=missing) as raised:
        settings(**values)
    shown = "".join(traceback.format_exception(raised.value))
    assert PASSWORD not in shown and "input_value" not in shown


def test_the_password_is_put_into_the_address_whatever_it_contains(settings) -> None:
    made = settings(database_url=URL, database_password=PASSWORD)
    url = make_url(made.database_url)
    assert (url.username, url.password, url.host, url.database) == ("someone", PASSWORD, "db.test", "rhyftwalker")
    assert PASSWORD not in repr(made) and "db.test" not in repr(made)


def test_an_address_with_a_password_is_used_as_it_is(settings) -> None:
    url = "postgresql+psycopg://someone:own@db.test:5432/rhyftwalker"
    assert settings(database_url=url, database_password="other").database_url == url


@pytest.fixture
def table(db_engine):
    """An engine like the application's, and a table that refuses things."""
    engine = build_engine(DatabaseTestSettings().test_database_url)
    with engine.connect() as connection:
        connection.execute(text(
            "CREATE TEMP TABLE machines (name text UNIQUE, address inet, port int CONSTRAINT real_port CHECK (port > 0))"
        ))  # fmt: skip
        connection.execute(text("INSERT INTO machines VALUES ('finance-dc01', '10.66.7.8', 22)"))
        connection.commit()
        yield connection
    engine.dispose()


@pytest.mark.parametrize(
    ("name", "address", "port", "kind", "kept"),
    [
        ("finance-dc01", "10.66.7.9", 22, IntegrityError, ["machines_name_key", "table machines", "SQLSTATE 23505"]),
        ("finance-dc02", "10.66.7.9", -1, IntegrityError, ["real_port", "SQLSTATE 23514"]),
        ("finance-dc02", "10.66.7.999", 22, DataError, ["a value was not accepted", "SQLSTATE 22P02"]),
    ],
)
def test_a_database_error_says_what_failed_but_not_with_which_values(table, name, address, port, kind, kept) -> None:
    statement = text("INSERT INTO machines VALUES (:name, CAST(CAST(:address AS text) AS inet), :port)")
    with pytest.raises(kind) as raised:
        table.execute(statement, {"name": name, "address": address, "port": port})
    shown = "".join(traceback.format_exception(raised.value))  # As logger.exception writes it.
    assert "finance" not in shown and "10.66.7" not in shown
    for part in [*kept, "INSERT INTO machines"]:
        assert part in str(raised.value)


def test_an_error_in_a_statement_keeps_its_explanation(table) -> None:
    with pytest.raises(ProgrammingError, match='relation "nowhere" does not exist'):
        table.execute(text("SELECT * FROM nowhere"))


def test_a_refused_connection_does_not_show_the_password() -> None:
    url = make_url("postgresql+psycopg://someone@127.0.0.1:1/rhyftwalker").set(password=PASSWORD)
    address = url.render_as_string(hide_password=False)
    with pytest.raises(DBAPIError) as raised:
        build_engine(address).connect()
    with pytest.raises(MaintenanceError) as refused:
        connect(address)
    for error in (raised.value, refused.value):
        shown = "".join(traceback.format_exception(error))
        assert PASSWORD not in shown and "127.0.0.1" in shown


def test_the_access_log_leaves_out_what_was_searched_for(caplog) -> None:
    configure_logging()
    configure_logging()
    log = logging.getLogger("uvicorn.access")
    assert len(log.filters) == 1
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        log.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:5", "GET", "/api/v1/routes/trace?destination=10.66.7.8", "1.1", 200)
    assert caplog.messages == ['127.0.0.1:5 - "GET /api/v1/routes/trace HTTP/1.1" 200']
