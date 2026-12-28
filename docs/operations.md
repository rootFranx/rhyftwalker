# Running RHYFTWALKER

Commands are run from the project folder. `COMPOSE` stands for
`docker compose -f infrastructure/docker/docker-compose.yml`.

## Install and sign in

```bash
COMPOSE up -d --build --wait
COMPOSE exec backend rhyftwalker link
```

The link works once, within 10 minutes. The browser it is opened in stays
signed in for up to 7 days, or until 12 hours pass without use.

| Command (`COMPOSE exec backend rhyftwalker ...`) | |
| --- | --- |
| `link` | Sign a browser in |
| `token NAME --days 30` | A token for a script, shown once. Send it as `Authorization: Bearer <token>` |
| `access` | Everything that currently has access |
| `revoke ID`, `revoke --all` | End it at once |

On Linux, `backups/` must be writable by user 10001, and the files in
`integrations/` readable by it: `sudo chown 10001 backups`.

## Backup

```bash
COMPOSE run --rm maintenance rhyftwalker backup
COMPOSE run --rm maintenance rhyftwalker backups
COMPOSE run --rm maintenance rhyftwalker verify FILE
```

Backups go to `backups/`: a `.dump` archive and a `.json` manifest with its
checksum and a fingerprint of every table. Keep the two together. It is safe
while RHYFTWALKER is in use.

`verify` restores the backup into a temporary database, compares every table,
and removes it again. Nothing else proves that a backup works.

**A backup is not encrypted** and holds everything recorded, including
operations deleted since. Copy it to encrypted storage, and delete old ones
when an engagement's data must be destroyed. Nothing is ever deleted from
`backups/` for you. Sign-in links, sessions and tokens are not in it.

## Restore

```bash
COMPOSE stop backend
COMPOSE run --rm maintenance rhyftwalker restore FILE
COMPOSE up -d --wait
```

Restoring never overwrites. It checks the file, backs up the current database,
restores beside it, compares every table, and only then swaps the two by
renaming them in one transaction. If anything fails before that, the current
database is untouched. It refuses while anything is connected.

The replaced database is kept as `rhyftwalker_replaced_<time>`. Once you are
sure, remove it:

```bash
COMPOSE exec postgres dropdb -U rhyftwalker rhyftwalker_replaced_<time>
```

## Upgrade

Get the new version, then `COMPOSE up -d --build --wait`. Before the backend
starts, the `maintenance` service backs the database up and applies every
migration in one transaction.

| If | Then |
| --- | --- |
| The backup cannot be written | Nothing is migrated |
| A migration fails | All of them are undone and the backend does not start. `COMPOSE logs maintenance` says why |
| The machine stops halfway | PostgreSQL undoes the transaction. Run the same command again |
| The database is from a newer version | Nothing is changed. Use the newer version, or restore a backup |

To go back a version, check out the earlier one and restore the backup named
`before-upgrade-from-...`. What was recorded since is only in the other
database. Versions before 0.6.0 have no `restore` command: run it before
checking them out.

## Archive, delete, remove, reject

| | What happens | Can be undone |
| --- | --- | --- |
| **Archive** an operation | Kept whole and read-only. Its tools are not contacted | Yes, restore it |
| **Delete** an operation | Every record is removed. The event log is kept, unless you choose to erase it | No |
| **Remove** a record | For a record entered by hand. The log keeps every value it held | No |
| **Reject** a record | For one a scan or tool reported. Hidden, but remembered, so the source cannot bring it back | Yes, accept it |

- Deleting needs the operation archived first and its exact name typed.
- With its history erased, only the date, the counts and an internal ID stay.
  Earlier backups and replaced databases still hold the rest.
- Removing a host takes its own interfaces and routes along. Anything else that
  refers to a record blocks its removal until dealt with: tunnels that start or
  end at a host, a tool that runs on it, interfaces on a network, a range
  authorised on it, dependencies on a tunnel.
- What a source reported cannot be removed, even after you confirm it, because
  that would erase where it came from.
- A dependency can be corrected or removed at any time; its tunnels stay.

## The event log

Every change is logged with when it happened, when it was logged, its source,
who asked for it, which record it concerns, and the values before and after.
The database refuses to change or delete events, except when an operation's
history is erased.

Events from before version 0.6.0 do not say who acted or which record they
concern. Those fields are empty for them, not guessed.
