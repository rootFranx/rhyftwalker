"""Backup, restore and upgrade, each against databases made for the test.

They are created on the test server, once db_engine has proved it is one, and
their names keep the _test suffix the safety check looks for.
"""
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import psycopg
import pytest
from alembic import command
from psycopg import sql

from app import cli
from app.core.config import Settings
from app.maintenance import backup as backups
from app.maintenance import upgrade as upgrades
from app.maintenance.database import (
    MaintenanceError,
    alembic_config,
    connect,
    fingerprints,
    head_revision,
    with_database,
)

BEFORE_THIS_BATCH = "2b7c4e9a1f60"
#: What the published version has.
LAST_RELEASE = "9c4b7e21d5f8"
OPERATION = uuid.uuid4()


@pytest.fixture
def server(db_engine):
    """The guarded test server's URL. Anything a test leaves on it is dropped."""
    url = db_engine.url.render_as_string(hide_password=False)

    def names() -> set[str]:
        with connect(url, "postgres") as connection:
            return {name for (name,) in connection.execute("SELECT datname FROM pg_database")}

    before = names()
    yield url
    for name in names() - before:
        with connect(url, "postgres", autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def new_database(server: str, revision: str | None = "head") -> str:
    name = f"m{uuid.uuid4().hex[:8]}_test"
    with connect(server, "postgres", autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    url = with_database(server, name)
    if revision:
        command.upgrade(alembic_config(url), revision)
    return url


def fill(url: str) -> None:
    """Rows as an earlier version wrote them, with values that are easy to spoil."""
    host = uuid.uuid4()
    with connect(url) as c:
        c.execute(
            "INSERT INTO operations (id, name, status, scope_definition) VALUES (%s, %s, 'active', %s)",
            (OPERATION, "Pivot — ünïcode 'quoted' \\ \n\ttabbed", json.dumps({"b": 1.10, "a": [None, "\u2192"]})),
        )
        c.execute(
            "INSERT INTO hosts (id, operation_id, hostname, primary_role, evidence_source) VALUES (%s, %s, 'kali', 'operator', 'manual')",
            (host, OPERATION),
        )
        for number in range(25):
            c.execute(
                "INSERT INTO events (operation_id, event_type, payload, source, occurred_at) "
                "VALUES (%s, 'host_added', %s, 'user', now() - make_interval(secs => %s))",
                (OPERATION, json.dumps({"host_id": str(host), "n": number}), number * 0.123456),
            )


def contents(url: str) -> dict:
    with connect(url) as connection:
        return fingerprints(connection)


def columns(url: str) -> dict[str, list[str]]:
    query = """SELECT table_name, column_name FROM information_schema.columns
               WHERE table_schema = 'public' AND table_name <> 'alembic_version' ORDER BY table_name, ordinal_position"""
    found: dict[str, list[str]] = {}
    with connect(url) as connection:
        for table, column in connection.execute(query):
            found.setdefault(table, []).append(column)
    return found


def values(url: str, of: dict[str, list[str]]) -> dict[str, list]:
    """Every value of these columns. An upgrade may add columns, but not touch the ones there were."""
    with connect(url) as connection:
        return {
            table: connection.execute(
                sql.SQL("SELECT {} FROM {} ORDER BY 1").format(
                    sql.SQL(", ").join(sql.SQL("{}::text").format(sql.Identifier(name)) for name in names),
                    sql.Identifier(table),
                )
            ).fetchall()
            for table, names in of.items()
        }


def run(url: str, folder: Path, monkeypatch, *arguments: str) -> int:
    settings = Settings(database_url=url, backup_dir=folder)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    return cli.main(list(arguments))


def database_names(server: str) -> set[str]:
    with connect(server, "postgres") as connection:
        return {name for (name,) in connection.execute("SELECT datname FROM pg_database")}


# -- backup and restore ---------------------------------------------------------


def test_a_backup_restores_to_identical_data(server, tmp_path) -> None:
    url = new_database(server)
    fill(url)
    original = contents(url)
    assert original["events"]["rows"] == 25
    made = backups.create_backup(url, tmp_path)
    assert made.manifest["tables"] == original
    assert backups.verify_backup(url, made.path) == made

    with connect(url) as connection:
        connection.execute("UPDATE operations SET name = 'spoiled'")
        connection.execute("DELETE FROM hosts")
    spoiled = contents(url)
    replaced, safety = backups.restore_backup(url, made.path, tmp_path)
    assert contents(url) == original
    # Neither the replaced database nor its last changes are lost.
    assert replaced is not None and contents(with_database(url, replaced)) == spoiled
    assert safety is not None and safety.manifest["tables"] == spoiled


def test_a_restored_database_works_like_the_original(server, tmp_path) -> None:
    """Not only the rows: sequences, constraints and the append-only guard."""
    url = new_database(server)
    fill(url)
    backups.restore_backup(url, backups.create_backup(url, tmp_path).path, tmp_path)
    assert upgrades.schema_problem(url) is None
    with connect(url, autocommit=True) as connection:
        insert = "INSERT INTO events (operation_id, event_type, payload, source, occurred_at) VALUES (%s, 'x', '{}', 'user', now()) RETURNING id"
        assert connection.execute(insert, (OPERATION,)).fetchone() == (26,)
        with pytest.raises(psycopg.errors.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM events")
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            connection.execute("INSERT INTO hosts (id, operation_id, primary_role, evidence_source) VALUES (gen_random_uuid(), gen_random_uuid(), 'pivot', 'x')")


def test_a_backup_cannot_sign_anyone_in(server, tmp_path) -> None:
    url = new_database(server)
    fill(url)
    with connect(url) as connection:
        connection.execute(
            "INSERT INTO access_grants VALUES (gen_random_uuid(), 'session', 'browser', 'SECRETHASH', now(), now() + interval '1 day', NULL)"
        )
    made = backups.create_backup(url, tmp_path)
    assert "access_grants" not in made.manifest["tables"]
    backups.restore_backup(url, made.path, tmp_path)
    with connect(url) as connection:
        assert connection.execute("SELECT count(*) FROM access_grants").fetchone() == (0,)


def test_a_backup_is_one_moment_even_while_being_written_to(server, tmp_path, monkeypatch) -> None:
    url = new_database(server)
    fill(url)
    before = contents(url)
    original = backups._run

    def write_meanwhile(program: str, *arguments: str, **options) -> None:
        if program == "pg_dump":
            with connect(url) as connection:
                connection.execute("UPDATE operations SET name = 'later'")
        original(program, *arguments, **options)

    monkeypatch.setattr(backups, "_run", write_meanwhile)
    made = backups.create_backup(url, tmp_path)
    assert made.manifest["tables"] == before != contents(url)
    backups.verify_backup(url, made.path)


@pytest.mark.parametrize("damage", ["archive", "manifest", "no manifest", "foreign manifest", "wrong contents"])
def test_a_damaged_backup_is_refused_and_changes_nothing(server, tmp_path, damage) -> None:
    url = new_database(server)
    fill(url)
    made = backups.create_backup(url, tmp_path)
    manifest = made.path.with_suffix(".json")
    if damage == "archive":
        data = bytearray(made.path.read_bytes())
        data[len(data) // 2] ^= 0xFF
        made.path.write_bytes(data)
    elif damage == "manifest":
        manifest.write_text("{", "utf-8")
    elif damage == "no manifest":
        manifest.unlink()
    elif damage == "foreign manifest":
        manifest.write_text('{"format": "other"}', "utf-8")
    else:
        changed = json.loads(manifest.read_text("utf-8"))
        changed["tables"]["hosts"]["rows"] += 1
        manifest.write_text(json.dumps(changed), "utf-8")
    before, names, files = contents(url), database_names(server), sorted(tmp_path.glob("*.dump"))
    with pytest.raises(MaintenanceError):
        backups.verify_backup(url, made.path)
    with pytest.raises(MaintenanceError):
        backups.restore_backup(url, made.path, tmp_path)
    assert contents(url) == before
    assert database_names(server) == names, "a temporary database was left behind"
    # A check of the contents happens after the safety backup; the others before it.
    assert set(files) <= set(tmp_path.glob("*.dump"))


def test_a_database_in_use_is_not_replaced(server, tmp_path) -> None:
    url = new_database(server)
    fill(url)
    made = backups.create_backup(url, tmp_path)
    before = contents(url)
    with connect(url) as busy:
        busy.execute("SELECT 1")
        with pytest.raises(MaintenanceError, match="in use"):
            backups.restore_backup(url, made.path, tmp_path)
    assert contents(url) == before


def test_a_failed_swap_leaves_the_current_database_in_place(server, tmp_path, monkeypatch) -> None:
    url = new_database(server)
    fill(url)
    made = backups.create_backup(url, tmp_path)
    before, names = contents(url), database_names(server)
    held = []

    def busy_after_check(_url: str, _name: str) -> int:
        held.append(connect(url))
        return 0

    monkeypatch.setattr(backups, "_others_connected", busy_after_check)
    with pytest.raises(MaintenanceError, match="unchanged"):
        backups.restore_backup(url, made.path, tmp_path)
    held[0].close()
    assert contents(url) == before and database_names(server) == names


def test_no_backup_is_left_half_written(server, tmp_path, monkeypatch) -> None:
    url = new_database(server)
    with pytest.raises(MaintenanceError, match="not writable"):
        backups.create_backup(url, tmp_path / "missing")
    monkeypatch.setattr(backups, "fingerprints", lambda _: (_ for _ in ()).throw(MaintenanceError("lost connection")))
    with pytest.raises(MaintenanceError, match="lost connection"):
        backups.create_backup(url, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_restoring_from_the_command_line_asks_first(server, tmp_path, monkeypatch, capsys) -> None:
    url = new_database(server)
    fill(url)
    assert run(url, tmp_path, monkeypatch, "backup") == 0
    [path] = tmp_path.glob("*.dump")
    assert run(url, tmp_path, monkeypatch, "verify", path.name) == 0
    before = contents(url)
    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert run(url, tmp_path, monkeypatch, "restore", path.name) == 1
    assert run(url, tmp_path, monkeypatch, "restore", f"../{tmp_path.name}/{path.name}") == 1
    assert contents(url) == before and len(list(tmp_path.glob("*.dump"))) == 1
    monkeypatch.setattr("builtins.input", lambda _: "restore")
    assert run(url, tmp_path, monkeypatch, "restore", path.name) == 0
    assert "every table identical" in capsys.readouterr().out
    assert contents(url) == before


def test_what_this_version_added_is_in_a_backup_too(server, tmp_path) -> None:
    url = new_database(server)
    fill(url)
    with connect(url) as c:
        c.execute(
            """UPDATE operations SET client = 'Acme', starts_on = '2026-01-01', included_ranges = '["10.0.0.0/8"]',
                      excluded_ranges = '["10.0.0.1/32"]', rules_of_engagement = 'Not at night'"""
        )
        c.execute("UPDATE hosts SET is_important = true")
        c.execute(
            """INSERT INTO routing_entries (id, host_id, destination, gateway, protocol, evidence_source)
               SELECT gen_random_uuid(), id, '10.5.0.0/24', '10.0.0.1', 'tcp', 'manual' FROM hosts"""
        )
        c.execute(
            """INSERT INTO alerts (id, operation_id, kind, subject_type, subject_id, status, summary, detail, occurrences,
                                   first_raised_at, raised_at, acknowledged_at, acknowledged_by)
               SELECT gen_random_uuid(), operation_id, 'host_unreachable', 'host', id, 'active', 'No route', '{"a": [1]}', 2,
                      now(), now(), now(), 'browser' FROM hosts"""
        )
    there = columns(url)
    original = values(url, there)
    assert len(original["alerts"]) == len(original["routing_entries"]) == 1
    made = backups.create_backup(url, tmp_path)
    with connect(url) as c:
        c.execute("DELETE FROM alerts")
        c.execute("UPDATE operations SET excluded_ranges = '[]'")
    backups.restore_backup(url, made.path, tmp_path)
    assert values(url, there) == original


# -- upgrades --------------------------------------------------------------------


@pytest.mark.parametrize("version", [BEFORE_THIS_BATCH, LAST_RELEASE])
def test_upgrading_keeps_every_existing_row_as_it_was(server, tmp_path, version) -> None:
    url = new_database(server, version)
    fill(url)
    there = columns(url)
    was = values(url, there)
    assert len(was["events"]) == 25 and was["hosts"] and was["operations"]
    original = "SELECT id, operation_id, event_type, payload::text, source, occurred_at, ingested_at FROM events ORDER BY id"
    with connect(url) as connection:
        events = connection.execute(original).fetchall()
    before = contents(url)
    result = upgrades.upgrade_database(url, tmp_path)
    assert result.before == version and result.backup is not None
    after = contents(url)
    assert values(url, there) == was
    with connect(url) as connection:
        assert connection.execute(original).fetchall() == events
        # Nobody recorded who acted then, so nothing is claimed now.
        invented = "SELECT count(*) FROM events WHERE actor IS NOT NULL OR entity_id IS NOT NULL OR entity_type IS NOT NULL"
        assert connection.execute(invented).fetchone() == (0,)
    # The backup made on the way goes back to the old version, and forward again.
    backups.restore_backup(url, result.backup.path, tmp_path)
    assert contents(url) == before
    upgrades.upgrade_database(url, tmp_path)
    assert contents(url)["events"] == after["events"]


def test_a_new_database_and_one_that_is_current_need_no_backup(server, tmp_path) -> None:
    url = new_database(server, None)
    assert upgrades.upgrade_database(url, tmp_path).before is None
    assert upgrades.upgrade_database(url, tmp_path).before == head_revision(alembic_config(url))
    assert list(tmp_path.iterdir()) == []


def test_the_migrations_and_the_models_describe_the_same_schema(server) -> None:
    url = new_database(server)
    command.check(alembic_config(url))
    # Triggers are not part of that comparison.
    with connect(url) as connection, connect(server) as from_models:
        query = "SELECT tgname, pg_get_triggerdef(oid), pg_get_functiondef(tgfoid) FROM pg_trigger WHERE NOT tgisinternal"
        assert connection.execute(query).fetchall() == from_models.execute(query).fetchall() != []


def test_where_a_tunnel_leads_is_filled_in_from_what_its_tool_reported(server) -> None:
    url = new_database(server, "5d1e8f0a3c72")
    fill(url)
    with connect(url) as c:
        reported = {
            "port_forward": {"listens_on": "127.0.0.1:8443", "forwards_to": "10.5.0.20:443"},
            "reverse_tunnel": {"listens_on": "[::]:2222", "forwards_to": "10.5.0.9:22"},
            "socks": {"listens_on": "127.0.0.1:1080", "forwards_to": "socks"},
            "other": {},
        }
        for number, (kind, details) in enumerate(reported.items()):
            tunnel = uuid.uuid4()
            c.execute(
                "INSERT INTO tunnels (id, operation_id, tunnel_type, technology, source_host_id, state, evidence_source, "
                "listener_port) SELECT %s, %s, %s, 'chisel', id, 'unknown', 'manual', %s FROM hosts",
                (tunnel, OPERATION, kind, 1000 + number),
            )
            c.execute(
                "INSERT INTO observations (id, operation_id, entity_type, entity_id, source_kind, source_ref, source_name, "
                "external_key, data, conflicts, first_observed_at, last_observed_at) "
                "VALUES (%s, %s, 'tunnel', %s, 'chisel', 'c', 'c', %s, %s, '{}', now(), now())",
                (uuid.uuid4(), OPERATION, tunnel, kind, json.dumps({"fields": {}, "details": details})),
            )
    with connect(url) as c:
        edited = c.execute("SELECT id, updated_at FROM tunnels ORDER BY id").fetchall()
    command.upgrade(alembic_config(url), "head")
    with connect(url) as c:
        found = c.execute("SELECT tunnel_type::text, listener_address, forwards_to FROM tunnels ORDER BY listener_port")
        assert found.fetchall() == [
            ("port_forward", "127.0.0.1", "10.5.0.20:443"),
            ("reverse_tunnel", "::", "10.5.0.9:22"),
            ("socks", "127.0.0.1", None),
            ("other", None, None),
        ]
        assert c.execute("SELECT id, updated_at FROM tunnels ORDER BY id").fetchall() == edited


@pytest.mark.parametrize("version", [BEFORE_THIS_BATCH, LAST_RELEASE])
def test_the_new_migration_can_be_undone(server, version) -> None:
    url = new_database(server, version)
    fill(url)
    before = contents(url)
    command.upgrade(alembic_config(url), "head")
    command.downgrade(alembic_config(url), version)
    assert contents(url) == before


BROKEN = '''
import sqlalchemy as sa
from alembic import op
revision, down_revision, branch_labels, depends_on = "ffffffffffff", "{head}", None, None
def upgrade():
    op.create_table("half_done", sa.Column("id", sa.Integer))
    op.execute("UPDATE operations SET name = 'half done'")
    {then}
'''


def broken_config(url: str, folder: Path, then: str):
    config = alembic_config(url)
    folder.mkdir()
    (folder / "broken.py").write_text(BROKEN.format(head=head_revision(config), then=then), "utf-8")
    versions = Path(config.get_main_option("script_location")) / "versions"
    config.set_main_option("version_locations", f"{versions}{os.pathsep}{folder}")
    return config


def test_a_failed_upgrade_undoes_every_migration_in_it(server, tmp_path) -> None:
    url = new_database(server, BEFORE_THIS_BATCH)
    fill(url)
    before = contents(url)
    config = broken_config(url, tmp_path / "versions", 'raise RuntimeError("disk full")')
    with pytest.raises(MaintenanceError, match="unchanged.*backup is at.*disk full"):
        upgrades.upgrade_database(url, tmp_path, config=config)
    assert contents(url) == before
    [made] = backups.list_backups(tmp_path)
    assert made.manifest["tables"] == before
    upgrades.upgrade_database(url, tmp_path)


def test_an_upgrade_killed_halfway_can_simply_be_run_again(server, tmp_path) -> None:
    url = new_database(server, BEFORE_THIS_BATCH)
    fill(url)
    before, there = contents(url), columns(url)
    was = values(url, there)
    broken_config(url, tmp_path / "versions", 'op.execute("SELECT pg_sleep(60)")')
    script = (
        "import sys; from pathlib import Path; from app.maintenance.upgrade import upgrade_database;"
        "from app.maintenance.database import alembic_config; url, folder = sys.argv[1:]; c = alembic_config(url);"
        "c.set_main_option('version_locations', c.get_main_option('script_location') + '/versions:' + folder + '/versions');"
        "upgrade_database(url, Path(folder), config=c)"
    )
    process = subprocess.Popen([sys.executable, "-c", script, url, str(tmp_path)], stderr=subprocess.DEVNULL)
    name = backups._database_name(url)
    sleeping = "SELECT count(*) FROM pg_stat_activity WHERE datname = %s AND query LIKE '%%pg_sleep%%'"
    with connect(server, "postgres", autocommit=True) as watcher:
        for _ in range(200):
            if watcher.execute(sleeping, (name,)).fetchone() == (1,):
                break
            time.sleep(0.1)
        else:
            pytest.fail("the upgrade never reached the slow migration")
        os.kill(process.pid, signal.SIGKILL)
        process.wait()
        # What the server does itself when it next notices the client is gone.
        watcher.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s", (name,))
        while watcher.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = %s", (name,)).fetchone() != (0,):
            time.sleep(0.05)
    assert contents(url) == before
    assert upgrades.upgrade_database(url, tmp_path).before == BEFORE_THIS_BATCH
    assert values(url, there) == was


def test_two_upgrades_do_not_run_at_once(server, tmp_path) -> None:
    url = new_database(server, BEFORE_THIS_BATCH)
    with connect(url, autocommit=True) as other:
        other.execute("SELECT pg_advisory_lock(%s)", (upgrades._LOCK,))
        with pytest.raises(MaintenanceError, match="Another upgrade"):
            upgrades.upgrade_database(url, tmp_path)


def test_no_upgrade_without_a_backup(server, tmp_path) -> None:
    url = new_database(server, BEFORE_THIS_BATCH)
    fill(url)
    before = contents(url)
    with pytest.raises(MaintenanceError, match="no backup was made"):
        upgrades.upgrade_database(url, tmp_path / "missing")
    assert contents(url) == before


def test_a_database_it_does_not_recognise_is_left_alone(server, tmp_path) -> None:
    newer = new_database(server)
    with connect(newer) as connection:
        connection.execute("UPDATE alembic_version SET version_num = 'fromthefuture'")
    with pytest.raises(MaintenanceError, match="newer version"):
        upgrades.upgrade_database(newer, tmp_path)
    assert "newer version" in (upgrades.schema_problem(newer) or "")
    foreign = new_database(server, None)
    with connect(foreign) as connection:
        connection.execute("CREATE TABLE someone_elses (id int)")
    with pytest.raises(MaintenanceError, match="did not make"):
        upgrades.upgrade_database(foreign, tmp_path)


def test_the_application_does_not_start_on_an_old_schema(server) -> None:
    assert "has not been upgraded" in (upgrades.schema_problem(new_database(server, BEFORE_THIS_BATCH)) or "")
    assert upgrades.schema_problem(new_database(server)) is None


def test_backups_made_within_one_second_do_not_collide(server, tmp_path) -> None:
    """A failed upgrade is often retried at once, and must not be stopped by its own backup."""
    url = new_database(server)
    for _ in range(3):
        backups.create_backup(url, tmp_path, "retry")
    assert len(backups.list_backups(tmp_path)) == 3


@pytest.mark.skipif(os.name == "nt", reason="Windows has no file modes; see scripts/protect-folders.ps1")
def test_a_backup_is_private_while_it_is_being_written(server, tmp_path, monkeypatch) -> None:
    url = new_database(server)
    seen = []
    original = backups._run

    def look(program: str, *arguments: str, **options) -> None:
        seen.extend(path.stat().st_mode & 0o777 for path in tmp_path.iterdir())
        original(program, *arguments, **options)
        seen.extend(path.stat().st_mode & 0o777 for path in tmp_path.iterdir())

    monkeypatch.setattr(backups, "_run", look)
    before = os.umask(0)
    try:
        backups.create_backup(url, tmp_path)
    finally:
        os.umask(before)
    seen += [path.stat().st_mode & 0o777 for path in tmp_path.iterdir()]
    assert len(seen) == 6 and set(seen) == {0o600}
