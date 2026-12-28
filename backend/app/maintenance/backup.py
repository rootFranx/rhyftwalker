"""Backups that are checked, and restores that never overwrite.

A backup is a pg_dump archive plus a manifest with its checksum and the
fingerprint of every table, both taken from the same database snapshot. That is
what lets a restore prove it brought back the same data.
"""
import hashlib
import json
import os
import re
import secrets
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from app.maintenance.database import (
    SECRET_TABLE,
    MaintenanceError,
    alembic_config,
    connect,
    connection_params,
    current_revision,
    fingerprints,
    knows_revision,
    tables,
    with_database,
)

FORMAT = "rhyftwalker-backup/1"


@dataclass(frozen=True)
class Backup:
    path: Path
    manifest: dict[str, Any]

    @property
    def rows(self) -> int:
        return sum(table["rows"] for table in self.manifest["tables"].values())


def _run(program: str, *arguments: str, url: str | None = None, database: str | None = None) -> None:
    environment = dict(os.environ)
    if url is not None:
        params = connection_params(url, database)
        # In the environment, because arguments are visible to every process.
        environment |= {
            "PGHOST": str(params["host"]),
            "PGPORT": str(params["port"]),
            "PGUSER": str(params["user"]),
            "PGPASSWORD": str(params["password"] or ""),
            "PGDATABASE": str(params["dbname"]),
        }
    try:
        done = subprocess.run([program, *arguments], env=environment, capture_output=True, text=True)
    except FileNotFoundError as error:
        raise MaintenanceError(f"{program} is not installed here.") from error
    if done.returncode != 0:
        raise MaintenanceError(f"{program} failed: {done.stderr.strip() or f'exit code {done.returncode}'}")


def _checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_path(path: Path) -> Path:
    return path.with_suffix(".json")


def _create_private(path: Path) -> None:
    """Readable by its owner only from the start, not once it is complete.
    Windows ignores this; there the folder decides. See docs/operations.md."""
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))


def create_backup(url: str, directory: Path, reason: str = "manual") -> Backup:
    """Safe while the application is running."""
    if not directory.is_dir() or not os.access(directory, os.W_OK):
        raise MaintenanceError(f"{directory} is missing or not writable, so no backup was made.")
    now = datetime.now(timezone.utc)
    name = f"rhyftwalker-{now:%Y%m%dT%H%M%S_%f}Z-{re.sub('[^a-z0-9]+', '-', reason.lower()).strip('-')}"
    path = directory / f"{name}.dump"
    partial = directory / f"{name}.partial"
    if path.exists():
        raise MaintenanceError(f"{path.name} already exists.")
    try:
        _create_private(partial)
        with connect(url) as connection:
            connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            connection.read_only = True
            revision = current_revision(connection)
            if revision is None:
                raise MaintenanceError("The database is empty, so there is nothing to back up.")
            row = connection.execute("SELECT pg_export_snapshot()").fetchone()
            assert row is not None
            _run(
                "pg_dump", "--format=custom", "--no-owner", "--no-privileges",
                f"--exclude-table-data={SECRET_TABLE}", f"--snapshot={row[0]}", f"--file={partial}",
                url=url,
            )  # fmt: skip
            contents = fingerprints(connection)
        _run("pg_restore", "--list", str(partial))
        manifest = {
            "format": FORMAT,
            "created_at": now.isoformat(),
            "reason": reason,
            "revision": revision,
            "sha256": _checksum(partial),
            "tables": contents,
        }
        with partial.open("rb") as file:
            os.fsync(file.fileno())
        partial.rename(path)
        # Written last: without a manifest the archive does not count as a backup.
        _create_private(_manifest_path(path))
        _manifest_path(path).write_text(json.dumps(manifest, indent=2) + "\n", "utf-8")
    except OSError as error:
        raise MaintenanceError(f"The backup could not be written: {error}") from error
    finally:
        partial.unlink(missing_ok=True)
    return Backup(path, manifest)


def read_backup(path: Path) -> Backup:
    """Refuses an archive that is incomplete or has changed since it was made."""
    if not path.is_file():
        raise MaintenanceError(f"There is no backup at {path}.")
    try:
        manifest = json.loads(_manifest_path(path).read_text("utf-8"))
    except (OSError, ValueError) as error:
        raise MaintenanceError(f"{path.name} has no readable manifest beside it, so it cannot be checked.") from error
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise MaintenanceError(f"The manifest of {path.name} is not one this version understands.")
    if _checksum(path) != manifest["sha256"]:
        raise MaintenanceError(f"{path.name} is damaged: its checksum does not match its manifest.")
    return Backup(path, manifest)


def list_backups(directory: Path) -> list[Backup]:
    """Newest first. Checks the manifest only; verify_backup checks the contents."""
    found = []
    for path in sorted(directory.glob("*.dump"), reverse=True):
        try:
            manifest = json.loads(_manifest_path(path).read_text("utf-8"))
            if manifest["format"] == FORMAT:
                found.append(Backup(path, manifest))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def _drop(url: str, database: str) -> None:
    with connect(url, "postgres", autocommit=True) as server:
        server.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database)))


def _restore_beside(url: str, backup: Backup, database: str) -> None:
    """Restore into a new database and prove the contents match the backup."""
    revision = backup.manifest["revision"]
    if not knows_revision(alembic_config(url), revision):
        raise MaintenanceError(
            f"{backup.path.name} was made by a newer version (schema {revision}). Restore it with that version."
        )
    with connect(url, "postgres", autocommit=True) as server:
        # Fails if the name is taken, so an existing database is never written to.
        server.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(database)))
    try:
        _run(
            "pg_restore", "--single-transaction", "--exit-on-error", "--no-owner", "--no-privileges",
            f"--dbname={database}", str(backup.path), url=url, database=database,
        )  # fmt: skip
        with connect(url, database) as connection:
            restored = fingerprints(connection)
        expected = backup.manifest["tables"]
        if restored != expected:
            different = sorted(t for t in restored.keys() | expected if restored.get(t) != expected.get(t))
            raise MaintenanceError(f"The restored data does not match the backup in: {', '.join(different)}.")
    except BaseException:
        _drop(url, database)
        raise


def _database_name(url: str) -> str:
    return str(connection_params(url)["dbname"])


def verify_backup(url: str, path: Path) -> Backup:
    """A full trial restore into a temporary database, which is then removed."""
    backup = read_backup(path)
    database = f"{_database_name(url)}_verify_{secrets.token_hex(4)}"
    _restore_beside(url, backup, database)
    _drop(url, database)
    return backup


def _others_connected(url: str, database: str) -> int:
    """A connection that was just closed is still listed for a moment, so one that stays is what counts."""
    with connect(url, "postgres", autocommit=True) as server:
        for _ in range(20):
            row = server.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = %s", (database,)).fetchone()
            count = int(row[0]) if row else 0
            if count == 0:
                break
            time.sleep(0.1)
        return count


def restore_backup(url: str, path: Path, directory: Path) -> tuple[str | None, Backup | None]:
    """Put a backup in place of the current database, which is kept.

    Returns what the replaced database is now called, and the backup made of
    it. Until the last step, which either happens completely or not at all, the
    current database is untouched."""
    backup = read_backup(path)
    current = _database_name(url)
    if _others_connected(url, current):
        raise MaintenanceError("The database is in use. Stop the backend first. Nothing was changed.")
    with connect(url) as connection:
        has_data = bool(tables(connection))
    safety = create_backup(url, directory, "before-restore") if has_data else None

    stamp = f"{datetime.now(timezone.utc):%Y%m%d%H%M%S}_{secrets.token_hex(2)}"
    incoming, replaced = f"{current}_incoming_{stamp}", f"{current}_replaced_{stamp}"
    _restore_beside(url, backup, incoming)
    try:
        with connect(url, "postgres") as server:
            for old, new in ((current, replaced), (incoming, current)):
                server.execute(
                    sql.SQL("ALTER DATABASE {} RENAME TO {}").format(sql.Identifier(old), sql.Identifier(new))
                )
    except psycopg.Error as error:
        _drop(url, incoming)
        raise MaintenanceError(f"The database could not be replaced, and is unchanged: {error}") from error
    return replaced, safety


__all__ = [
    "Backup",
    "create_backup",
    "list_backups",
    "read_backup",
    "restore_backup",
    "verify_backup",
    "with_database",
]
