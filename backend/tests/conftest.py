"""Shared pytest fixtures.

The database fixtures create and drop every table, so they require a dedicated
database at RHYFTWALKER_TEST_DATABASE_URL and refuse to touch the development
one -- see tests/db_safety.py. Each test then runs in a transaction that is
rolled back afterwards.
"""
from collections.abc import Generator
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.background import get_integration_files, get_job_runner, get_session_factory
from app.core.access import issue
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.discovery.jobs import JobRunner
from app.main import create_app
from app.models import Base, GrantKind
from tests.db_safety import (
    DatabaseTestSettings,
    assert_safe_database_name,
    require_safe_test_database_url,
)


# A developer's own .env must not decide what the tests see. The database
# addresses stay: db_safety needs to know which one is in use.
for _name in ("cors_origins", "allowed_hosts", "public_url", "api_docs"):
    setattr(get_settings(), _name, Settings.model_fields[_name].get_default(call_default_factory=True))

#: The guard only answers to the names it is told to.
BASE_URL = "http://localhost"


@pytest.fixture
def client() -> TestClient:
    """For endpoints that need no database; anything else uses db_client."""
    app = create_app()

    def _no_database() -> None:
        raise RuntimeError("The client fixture has no database; use db_client instead.")

    app.dependency_overrides[get_db] = _no_database
    return TestClient(app, base_url=BASE_URL)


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
def anonymous_client(
    db_session: Session, session_factory: sessionmaker[Session], integration_files: Path
) -> Generator[TestClient, None, None]:
    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        # As app.core.db.get_db does, so a refused request leaves nothing behind.
        try:
            yield db_session
            db_session.commit()
        except Exception:
            db_session.rollback()
            raise

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_job_runner] = lambda: JobRunner(session_factory, inline=True)
    app.dependency_overrides[get_integration_files] = lambda: integration_files
    with TestClient(app, base_url=BASE_URL) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def db_client(anonymous_client: TestClient, db_session: Session) -> TestClient:
    """Signed in, as a browser would be."""
    token, _ = issue(db_session, GrantKind.SESSION, "browser", timedelta(hours=1))
    db_session.commit()
    anonymous_client.headers["Authorization"] = f"Bearer {token}"
    return anonymous_client
