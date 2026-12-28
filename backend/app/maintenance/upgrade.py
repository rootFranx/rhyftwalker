"""Brings the database to the version this code expects, with a way back.

All pending migrations run in one transaction, so an interrupted upgrade
leaves the database as it was and can simply be run again.
"""
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.maintenance.backup import Backup, create_backup
from app.maintenance.database import (
    MaintenanceError,
    alembic_config,
    connect,
    current_revision,
    head_revision,
    knows_revision,
)

#: Any fixed number will do; it keeps two upgrades from running at once.
_LOCK = 7_460_218_351


@dataclass(frozen=True)
class Upgrade:
    before: str | None
    after: str
    backup: Backup | None


def schema_problem(url: str) -> str | None:
    """Why the application should not run on this database, if it should not."""
    config = alembic_config(url)
    with connect(url) as connection:
        found = current_revision(connection)
    if found == head_revision(config):
        return None
    if found is not None and not knows_revision(config, found):
        return f"The database is from a newer version of RHYFTWALKER (schema {found})."
    return "The database has not been upgraded for this version. Run the maintenance service."


def upgrade_database(url: str, backups: Path, *, config: Config | None = None) -> Upgrade:
    config = config or alembic_config(url)
    head = head_revision(config)
    with connect(url, autocommit=True) as guard:
        row = guard.execute("SELECT pg_try_advisory_lock(%s)", (_LOCK,)).fetchone()
        if row is None or not row[0]:
            raise MaintenanceError("Another upgrade is running.")
        before = current_revision(guard)
        if before == head:
            return Upgrade(before, head, None)
        if before is not None and not knows_revision(config, before):
            raise MaintenanceError(
                f"The database is from a newer version of RHYFTWALKER (schema {before}). Nothing was changed."
            )
        backup = create_backup(url, backups, f"before-upgrade-from-{before}") if before else None
        try:
            command.upgrade(config, "head")
        except Exception as error:
            where = f" A backup is at {backup.path}." if backup else ""
            raise MaintenanceError(
                f"The upgrade failed and was undone, so the database is unchanged.{where} Cause: {error}"
            ) from error
        return Upgrade(before, head, backup)
