"""Connections and comparisons shared by backup, restore and upgrade."""
from pathlib import Path
from typing import Any

import psycopg
from alembic.config import Config
from alembic.script import ScriptDirectory
from psycopg import sql
from sqlalchemy.engine import make_url

#: Never copied: a backup must not be able to sign anyone in.
SECRET_TABLE = "access_grants"
_ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


class MaintenanceError(Exception):
    """Something the operator has to deal with; the message says what."""


def connection_params(url: str, database: str | None = None) -> dict[str, Any]:
    parts = make_url(url)
    return {
        "host": parts.host,
        "port": parts.port or 5432,
        "user": parts.username,
        "password": parts.password,
        "dbname": database or parts.database,
    }


def connect(url: str, database: str | None = None, **options: Any) -> psycopg.Connection[Any]:
    try:
        return psycopg.connect(**connection_params(url, database), connect_timeout=10, **options)
    except psycopg.OperationalError as error:
        raise MaintenanceError(f"Could not connect to the database: {error}") from error


def with_database(url: str, database: str) -> str:
    return make_url(url).set(database=database).render_as_string(hide_password=False)


def alembic_config(url: str) -> Config:
    config = Config(str(_ALEMBIC_INI))
    config.set_main_option("script_location", str(_ALEMBIC_INI.parent / "alembic"))
    config.attributes["database_url"] = url
    return config


def head_revision(config: Config) -> str:
    head = ScriptDirectory.from_config(config).get_current_head()
    assert head is not None
    return head


def knows_revision(config: Config, revision: str) -> bool:
    return revision in {item.revision for item in ScriptDirectory.from_config(config).walk_revisions()}


def tables(connection: psycopg.Connection[Any]) -> list[str]:
    rows = connection.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
    return [name for (name,) in rows]


def current_revision(connection: psycopg.Connection[Any]) -> str | None:
    """None for an empty database. One with unknown contents is an error."""
    present = tables(connection)
    if "alembic_version" not in present:
        if present:
            raise MaintenanceError("This database holds tables that RHYFTWALKER did not make. Nothing was changed.")
        return None
    row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    return row[0] if row else None


def fingerprints(connection: psycopg.Connection[Any]) -> dict[str, dict[str, Any]]:
    """Row count and content hash of every table, independent of row order.

    Two databases with equal fingerprints hold the same values in every row."""
    connection.execute("SET LOCAL timezone = 'UTC'")
    connection.execute("SET LOCAL datestyle = 'ISO'")
    result: dict[str, dict[str, Any]] = {}
    for name in tables(connection):
        if name == SECRET_TABLE:
            continue
        query = sql.SQL(
            "SELECT count(*), md5(coalesce(string_agg(h, '' ORDER BY h COLLATE \"C\"), '')) "
            "FROM (SELECT md5(t::text) AS h FROM {} AS t) AS hashed"
        ).format(sql.Identifier(name))
        row = connection.execute(query).fetchone()
        assert row is not None
        result[name] = {"rows": row[0], "md5": row[1]}
    return result
