# Security

RHYFTWALKER runs on one operator's machine. It has no accounts or roles: whoever
can run commands in its containers is the operator.

## Reporting a vulnerability

Report it privately on GitHub:
[open a private report](https://github.com/rootFranx/rhyftwalker/security/advisories/new),
or go to the repository's security tab and choose **Report a vulnerability**. This
needs a GitHub account. Only you and the maintainers can see the report. Please do not
mention the problem in an issue, a pull request or a discussion.

A useful report has:

- the version or commit, and how it was installed;
- what an attacker needs to have or be able to do beforehand;
- the steps to repeat it, and what happens.

Never include data from a real engagement: no addresses, host names, credentials,
backups or screenshots of a client's network. Made-up records are enough.

Only the newest version on the `main` branch gets fixes. What is already known not
to be protected is listed at the [end of this page](#what-it-does-not-protect-against).

## Why there is a sign-in at all

Listening only on 127.0.0.1 keeps other machines out. It does not keep out web
pages in the operator's own browser, or a hostile service on another local
port, which is what a tunnel forwarded to a target is.

## How it works

- `rhyftwalker link` prints a link holding a random code. Only someone with
  access to Docker can run it. The code is after the `#`, so it is never sent
  as part of a page address, and the interface removes it from the address bar.
- The interface trades the code for a session token and sends that in a header.
  **There is no cookie.** A browser sends a localhost cookie to every port on
  localhost, including forwarded ones, and attaches it to requests other pages
  make. A header has neither problem.
- **Browsers only ever use `127.0.0.1`.** They look for `localhost` at the IPv6
  address `::1` first. RHYFTWALKER does not listen there, so another program or
  a forwarded port could, and would be given the session. Opening the interface
  as `localhost` redirects to `127.0.0.1` and clears anything kept there.
- A session ends 7 days after signing in, or once nobody has used the browser
  for 12 hours. Only input from a person counts, not the page refreshing itself.
- A link that is wrong, used or expired never ends the session already there.
- A script's token can do everything the operator can. Give each script its own,
  with a short life, and revoke it when done.
- Only SHA-256 hashes of codes and tokens are stored, and backups leave them out.
- Each request is checked before anything else runs:

| Check | Stops |
| --- | --- |
| `Host` must be localhost or 127.0.0.1 | A hostile name pointed at this machine (DNS rebinding) |
| `Origin`, if sent, must be the interface at `127.0.0.1` | Requests from other pages and other local ports |
| `Sec-Fetch-Site` must not say another site | Images, scripts, frames and links, which send no `Origin` |
| A body must be JSON of a stated, limited size | Forms and other requests a browser sends without asking first |
| A valid token | Everything else |

- Live events need the same sign-in, sent in a header and never in the address. An
  open connection ends within seconds of its session ending or being revoked, and
  does not count as use.
- The interface's content policy runs only its own scripts, connects only to the
  API, and refuses to be framed.
- The database has no published port, and its network has no way out. The
  backend and the interface run without root, without capabilities and on a
  read-only file system.

## What has been tested

In the backend suite: every endpoint without a token, with a wrong one and with
a link in place of one; used, expired, idle and revoked access; an open page
that keeps refreshing; foreign, `null`
and other-port origins; spoofed and duplicate hosts; bodies that need no
preflight; oversized bodies.

In Chromium with the operator signed in, and with the browser's own protection
for local addresses switched off: a page on another site and one on another
local port trying to read and write with fetch, forms, images, scripts,
frames and `EventSource`; an impostor listening on `[::1]` at both ports; a rebound name reaching the API and the interface; injected scripts.

Not tested: Firefox and Safari, a penetration test by someone else, and denial
of service.

## What it does not protect against

- Someone with your user account, or with access to Docker. They can create a
  link or read the database.
- A malicious browser extension, or script running inside the interface: the
  token is in the page's local storage.
- Other accounts on the same Windows machine reading `backups/` and
  `integrations/`, until `scripts/protect-folders.ps1` has been run.
- Loss of the disk. The database and the backups are not encrypted; use full
  disk encryption.
- Someone who can read `infrastructure/docker/.env` or run `docker inspect` has the
  database password. Nothing outside Docker can reach the database on Windows
  and macOS. On Linux, local users can reach container addresses.
- The backend connects as the administrator of the database, so the append-only event
  log guards against mistakes, not against someone who controls the backend. They
  could also run commands inside the database container.
- A backup from someone else. Restoring or verifying one runs what is in it; see
  [Restore](operations.md#restore).
