"""The `rhyftwalker` command. See docs/operations.md for how to run each part."""
import argparse
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from app.core.access import LINK_LIFETIME, issue, list_grants, revoke
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.maintenance import backup as backups
from app.maintenance.database import MaintenanceError
from app.maintenance.upgrade import upgrade_database
from app.models.access import LABEL_LENGTH, GrantKind


def _when(value: datetime | str) -> str:
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    return f"{moment:%Y-%m-%d %H:%M} UTC"


def _token_name(text: str) -> str:
    name = text.strip()
    if not 1 <= len(name) <= LABEL_LENGTH or not name.isprintable():
        raise argparse.ArgumentTypeError(f"use 1 to {LABEL_LENGTH} printable characters, not {len(name)}")
    return name


def _link(_: argparse.Namespace) -> None:
    with SessionLocal() as session:
        code, _grant = issue(session, GrantKind.LINK, "sign-in link", LINK_LIFETIME)
        session.commit()
    # After the #, so the browser never sends it as part of an address.
    print(f"{get_settings().public_url}/#sign-in={code}")
    minutes = int(LINK_LIFETIME.total_seconds() // 60)
    print(f"Open this to sign in. It works once, within {minutes} minutes.", file=sys.stderr)


def _token(args: argparse.Namespace) -> None:
    with SessionLocal() as session:
        secret, grant = issue(session, GrantKind.TOKEN, args.name, timedelta(days=args.days))
        expires = grant.expires_at
        session.commit()
    print(secret)
    print(f"Send it as 'Authorization: Bearer …' until {_when(expires)}. It is not shown again.", file=sys.stderr)


def _access(_: argparse.Namespace) -> None:
    with SessionLocal() as session:
        for grant in list_grants(session):
            used = _when(grant.last_used_at) if grant.last_used_at else "never"
            print(f"{grant.id}  {grant.kind:<8} {grant.label:<20} used {used}, ends {_when(grant.expires_at)}")


def _revoke(args: argparse.Namespace) -> None:
    if not args.all and args.id is None:
        raise MaintenanceError("Name one id from `rhyftwalker access`, or use --all.")
    with SessionLocal() as session:
        count = revoke(session, None if args.all else args.id)
        session.commit()
    print(f"Ended {count}.")


def _upgrade(args: argparse.Namespace) -> None:
    result = upgrade_database(get_settings().database_url, args.directory)
    if result.before == result.after:
        print("The database is up to date.")
        return
    if result.backup:
        print(f"Backed up to {result.backup.path.name} first.")
    print(f"Upgraded the database from {result.before or 'empty'} to {result.after}.")


def _backup(args: argparse.Namespace) -> None:
    made = backups.create_backup(get_settings().database_url, args.directory)
    print(f"Wrote {made.path.name}, {made.rows} rows. Check it with: rhyftwalker verify {made.path.name}")


def _backups(args: argparse.Namespace) -> None:
    for item in backups.list_backups(args.directory):
        print(f"{item.path.name}  {_when(item.manifest['created_at'])}  {item.rows} rows, {item.manifest['reason']}")


def _verify(args: argparse.Namespace) -> None:
    checked = backups.verify_backup(get_settings().database_url, args.directory / args.file)
    print(f"{checked.path.name} restores completely: {checked.rows} rows, every table identical.")


def _restore(args: argparse.Namespace) -> None:
    path = args.directory / args.file
    chosen = backups.read_backup(path)
    if not args.yes:
        print(f"This replaces the current database with {path.name}, from {_when(chosen.manifest['created_at'])}.")
        print("The current database is backed up, and also kept under another name.")
        if input("Type 'restore' to continue: ").strip() != "restore":
            raise MaintenanceError("Nothing was changed.")
    replaced, safety = backups.restore_backup(get_settings().database_url, path, args.directory)
    print(f"Restored {path.name}, every table identical.")
    print(f"The previous database is now called {replaced}.")
    if safety:
        print(f"It was also backed up to {safety.path.name}.")
    print("Start RHYFTWALKER as usual: an older schema is upgraded on the way. You will need to sign in again.")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rhyftwalker")
    parser.set_defaults(directory=get_settings().backup_dir)
    commands = parser.add_subparsers(required=True, metavar="command")

    def add(name: str, run: object, description: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=description, description=description)
        command.set_defaults(run=run)
        return command

    add("link", _link, "print a one-time sign-in link")
    token = add("token", _token, "print a new token for a script")
    token.add_argument("name", type=_token_name, help="what will use it, shown in the event log")
    token.add_argument("--days", type=int, choices=range(1, 366), default=30, metavar="1-365")
    add("access", _access, "list open sessions, links and tokens")
    ended = add("revoke", _revoke, "end a session or token")
    ended.add_argument("id", nargs="?", type=uuid.UUID)
    ended.add_argument("--all", action="store_true")
    add("upgrade", _upgrade, "upgrade the database, backing it up first")
    add("backup", _backup, "back up the database")
    add("backups", _backups, "list backups")
    add("verify", _verify, "test a backup by restoring it to a temporary database").add_argument("file")
    restore = add("restore", _restore, "replace the database with a backup")
    restore.add_argument("file")
    restore.add_argument("--yes", action="store_true", help="do not ask")
    return parser


def main(arguments: list[str] | None = None) -> int:
    args = _parser().parse_args(arguments)
    try:
        # Names, not paths, so nothing outside the backup folder is read.
        if "file" in args and args.file != Path(args.file).name:
            raise MaintenanceError("Give the name of a file in the backup folder.")
        args.run(args)
    except MaintenanceError as error:
        print(error, file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("Stopped. Nothing was changed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
