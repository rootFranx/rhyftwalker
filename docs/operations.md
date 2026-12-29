# Running RHYFTWALKER

Commands are run from the project folder. `COMPOSE` stands for
`docker compose -f infrastructure/docker/docker-compose.yml`.

## Install and sign in

Once, before the first start: copy `infrastructure/docker/.env.example` to `.env` in the
same folder and put a password for the database in it. See
[The database password](#the-database-password).

```bash
COMPOSE up -d --build --wait
COMPOSE exec backend rhyftwalker link
```

The link works once, within 10 minutes. The browser it is opened in stays
signed in for up to 7 days, or until nobody has used it for 12 hours. Use means a
click, a key press, a scroll or a touch. An open page refreshing itself does not
count.

| Command (`COMPOSE exec backend rhyftwalker ...`) | |
| --- | --- |
| `link` | Sign a browser in |
| `token NAME --days 30` | A token for a script, shown once. Send it as `Authorization: Bearer <token>` to `http://127.0.0.1:18080`. It can do everything you can, including delete, until it ends |
| `access` | Everything that currently has access |
| `revoke ID`, `revoke --all` | End it at once |

## Who can open the folders

`backups/` holds everything recorded, and `integrations/` holds tool passwords
and logs. Neither is encrypted. `infrastructure/docker/.env` holds the database password.

**Windows.** A folder made outside your user profile can usually be read, and
often changed, by every account on the machine. Someone signed in as another
user could copy an engagement's data, read a Ligolo-ng password, or replace a
backup together with its manifest so that it still passes its check. Run this
once, as the account you use RHYFTWALKER with:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/protect-folders.ps1
```

It limits both folders, everything put in them later, and `.env` to your account,
administrators and Windows itself, and checks the result. Administrators can
always get in; only encryption keeps them out. A file **moved** in from
elsewhere keeps its old permissions, so run it again after moving one. The file
modes RHYFTWALKER sets have no effect on Windows. To undo it:
`icacls backups /reset /T`, and the same for `integrations`.

**Linux.** Backup files are created readable by their owner only, user 10001 in
Docker. `backups/` must be writable by user 10001, and the files in
`integrations/` readable by it:

```bash
sudo chown 10001 backups && sudo chmod 750 backups
chmod 600 infrastructure/docker/.env
```

With 750 your own group can still list the folder, which Git needs, but not read the
backups in it. Reading or copying one takes `sudo`. After putting a password file in
`integrations/`, give it to that user alone:

```bash
sudo chown 10001 integrations/ligolo-password && sudo chmod 600 integrations/ligolo-password
```

## The database password

It is only in `infrastructure/docker/.env`, as `RHYFTWALKER_DATABASE_PASSWORD`. Compose
gives it to PostgreSQL, `maintenance` and the backend, and starts nothing if it
is missing or empty. Use letters and digits, because Compose gives `$`, `#` and
quotes a meaning of their own. `docker compose config` and `docker inspect` show it, so
do not share what they print.

PostgreSQL reads it only when it creates a new database. For one that exists,
including any from before a password had to be chosen, change both, in this
order:

1. Back up, and `verify` the backup.
2. `COMPOSE exec postgres psql -U rhyftwalker -c "\password"` asks for the new
   password twice. It is not shown, and is encrypted before it is sent.
3. Put the same one in `.env`.
4. `COMPOSE up -d --wait`

If the two differ, the backend does not start and `COMPOSE logs maintenance` says that
password authentication failed. Nothing is lost: repeat steps 2 to 4. Records,
backups and sessions do not depend on the password. A restored backup keeps the
current one.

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

**Only restore backups you made yourself.** Restoring runs the SQL in the file as the
database's administrator, so a prepared file could run commands in the database
container. The checksum finds damage and not tampering: whoever can change the file
can change its manifest too. The same goes for `verify`, which also restores.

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

## Version 0.7.0 with live operations

This migration, `4e8a1d6c93b7`, only adds: the engagement's fields, whether a host is
important, a route's protocol, and the table for alerts. No recorded value is
changed. Undoing it with `alembic downgrade` drops just those, so restoring the
backup made before the upgrade is only needed to get rid of what was recorded since.
Tunnels that were already disconnected raise their alerts when the backend first
starts.

## Version 1.0.0

This migration, `7b3f9d20e6a1`, only adds two empty tables: operators' notes, and how the
topology was arranged. No existing table is touched. Undoing it with `alembic downgrade`
drops just those two, with the notes in them.

## The engagement

**Edit engagement** on the Overview keeps the client, the dates, the rules and the
ranges. The rules of engagement and the notes are for reading. The dates and ranges
are enforced by the backend, whoever asks:

| | When a range is authorised, and when a scan starts | While it runs |
| --- | --- | --- |
| Outside the included ranges, even partly | Refused | The scan stops |
| Excluded | Refused if nothing else is left. Otherwise only the rest is scanned | Never contacted. An exclusion added now ends the scan |
| Before the first day or after the last | A scan is refused | The scan stops |

- No included ranges means that no limit was recorded. Exclusions always hold.
- There is no way to override this. If the engagement changed, change the record; the
  log keeps the old one.
- A day counts as over once it is over in every time zone.
- Hosts and networks outside the engagement can still be recorded, because pivots
  often are. They are marked.
- RHYFTWALKER does not see what other tools do, and cannot keep them inside.

## Alerts

| Alert | Raised when | Over when |
| --- | --- | --- |
| Lost tunnel | It is reported disconnected | It is reported connected or reachable |
| Silent tool | It has not answered several times in a row. Its tunnels are then unknown, not disconnected | It answers |
| Conflict | A source reports something else than what is recorded | It is settled |
| Out of date | A tunnel, or a host that carries one, is important, or has the operator or pivot role, was not seen for a while | It is seen again |
| No route | None leads to a host marked *Important* from any host with the operator role | A route is recorded again |

- An alert is shown on every page until it is acknowledged, except for records that
  are only out of date. Acknowledged means seen and not solved. If it happens again
  it is new, and it is still the same alert.
- *Recovered* means that it was seen to be well. *Closed* means that the record was
  removed or is no longer watched.
- Alerts are worked out from what is recorded. Nothing is sent to test a tunnel.
- Alerts of an archived operation stay as they are.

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

## Report and export

**Report** in the navigation makes the engagement report, JSON and CSV from the records
as they are at that moment. Nothing is stored and nothing is sent. Tick under **Leave out**
what the reader should not get; the report says on its first page what is missing.

Leaving out MAC addresses also removes them from notes, evidence and the history.
Host names, IP addresses and the name of the operation are always included, and a note
can contain anything its author wrote. Read a report before passing it on: it holds
everything needed to find the way through the client's network.

## The event log

Every change is logged with when it happened, when it was logged, its source,
who asked for it, which record it concerns, and the values before and after.
The database refuses to change or delete events, except when an operation's
history is erased. Emptying the whole table with `TRUNCATE` is not refused;
nothing in RHYFTWALKER does that, and it needs direct access to the database.

Events from before version 0.6.0 do not say who acted or which record they
concern. Those fields are empty for them, not guessed.
