"""Shared pytest fixtures.

Phase 1 needed only a plain TestClient (see test_health.py). Phase 2
adds a database-backed fixture set: one engine per test session, and a
transaction per test thats rolled back afterward, so tests dont leak
state into each other and dont require recreating the schema on every
run.

The database fixtures create and drop every table, so they require a
dedicated Postgres database at RHYFTWALKER_TEST_DATABASE_URL (the
postgres-test service in docker-compose) and refuse to touch the
development database -- see tests/db_safety.py. They are
integration tests by nature (Section 11 of the architecture review) and
are not expected to run in a network-less sandbox; see
docs/development/PHASE_2_LOG.md for what actually ran where.
"""
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.background import get_integration_files, get_job_runner, get_session_factory
from app.core.config import get_settings
from app.core.db import get_db
from app.discovery.jobs import JobRunner
from app.main import create_app
from app.models import Base
from tests.db_safety import (
    DatabaseTestSettings,
    assert_safe_database_name,
    require_safe_test_database_url,
)


@pytest.fixture
def client() -> TestClient:
    """For endpoints that need no database; anything else uses db_client."""
    app = create_app()

    def _no_database() -> None:
        raise RuntimeError("The client fixture has no database; use db_client instead.")

    app.dependency_overrides[get_db] = _no_database
    return TestClient(app)


@pytest.fixture(scope="session")
def db_engine():
    dev_url = get_settings().database_url
    test_url = require_safe_test_database_url(DatabaseTestSettings().test_database_url, dev_url)
    engine = create_engine(test_url, future=True)
    # Ask the server where we actually landed before creating or dropping anything.
    with engine.connect() as connection:
        actual_name = connection.execute(text("SELECT current_database()")).scalar_one()
    assert_safe_database_name(actual_name, dev_url)

    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


def _session_factory(connection) -> sessionmaker[Session]:
    # Savepoints, so a commit or rollback in the code under test stays inside
    # the transaction that the fixture throws away.
    return sessionmaker(
        bind=connection, autoflush=False, join_transaction_mode="create_savepoint"
    )


@pytest.fixture
def db_session(db_engine) -> Generator[Session, None, None]:
    connection = db_engine.connect()
    transaction = connection.begin()
    session = _session_factory(connection)()
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def session_factory(db_session: Session) -> sessionmaker[Session]:
    """For code that opens its own sessions. They see, and share, the test's transaction."""
    return _session_factory(db_session.connection())


@pytest.fixture
def integration_files(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
def db_client(
    db_session: Session, session_factory: sessionmaker[Session], integration_files: Path
) -> Generator[TestClient, None, None]:
    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_job_runner] = lambda: JobRunner(session_factory, inline=True)
    app.dependency_overrides[get_integration_files] = lambda: integration_files
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
