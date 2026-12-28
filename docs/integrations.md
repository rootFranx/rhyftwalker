# Connecting Ligolo-ng and Chisel

RHYFTWALKER reads these tools and never controls them. Tunnels declared by hand
keep working whether or not a tool is connected.

**Verification status.**

- **Ligolo-ng:** run against the real v0.9.3 proxy and agents on Linux, in an
  isolated Docker lab on 2026-12-29. Other versions, Windows proxies, and
  tunnels to real sites have not been tried.
- **Chisel:** follows the source of v1.13.1 and is tested with mocked answers
  only. It has **not** been run against a real server: Microsoft Defender
  blocked the official binary (`HackTool:Linux/Chisel`) before it could be
  checked or started. Treat its log parsing, session detection and state
  changes as unproven until that has been done.

## The integrations folder

`integrations/` in the project root is mounted read-only into the backend. It
holds the Ligolo-ng password file and the Chisel log. Git ignores what you put
there. A connection names a file in this folder; no other path is accepted, and
a password is never stored in the database or shown.

When the backend runs in Docker and the tool on the same machine, the tool's
address is `http://host.docker.internal:<port>`. On Linux that name leads to
Docker's bridge address, so a tool listening only on 127.0.0.1 cannot be
reached; have it listen on the bridge address (usually 172.17.0.1).

## Ligolo-ng (0.8 or later)

1. In the proxy's configuration file, switch on the API and set a user:

   ```yaml
   web:
     enabled: true
     listen: 127.0.0.1:8080
     users:
       ligolo: choose-a-password
   ```

   Ligolo-ng replaces the password with its hash when it starts. Without a
   `users` entry it accepts `ligolo` / `password`, so do set one.

2. Write the same password, and nothing else, to `integrations/ligolo-password`.
3. Start the proxy with that configuration. It needs the rights to create TUN
   interfaces, as always. RHYFTWALKER needs no extra rights.
4. Discovery > Tunnel tools > Connect a tool.

| Collected | From |
| --- | --- |
| Agents, as discovered pivots, with name, session and remote address | `/api/v1/agents` |
| Each agent's interfaces, addresses and MACs, and so its networks | `/api/v1/agents` |
| Tunnel state and TUN interface | `/api/v1/agents` |
| Active routes on the proxy's TUN interfaces | `/api/v1/interfaces` |
| Listeners, as reverse tunnels, with their addresses | `/api/v1/listeners` |

How state is decided:

| Ligolo-ng says | Recorded as |
| --- | --- |
| Tunnel running | connected |
| Not running, but one of the agent's listeners is online | reachable |
| Not running, nothing else known | disconnected, with a note |
| Proxy not answering, three checks in a row | unknown |

Limits: the API is marked experimental by its author. It keeps listing agents
that have gone and does not say so, which is why an idle agent is never called
connected. It does not report the proxy's version, so that stays unknown.

Seen with the real tool:

- When an agent freezes or its network drops silently, Ligolo-ng itself keeps
  saying "running" until its own keepalive fails, about 40 seconds later.
  RHYFTWALKER shows connected for as long.
- After an agent reconnects, Ligolo-ng restores its tunnel and listeners by
  itself, and RHYFTWALKER follows on the next check.
- A session is named after the MAC address of the agent's first network card.
  If that changes, Ligolo-ng lists the same machine twice until the proxy
  restarts. RHYFTWALKER keeps one host when it can tell, with both tunnels.
- Restarting the proxy clears its list. The earlier tunnels then become
  disconnected and stale.

## Chisel (1.12 or later)

Chisel has no management API. The adapter uses its health check together with
the session lines in its log. A tunnel is connected only while the server
answers **and** the log shows the session open since the server last started.

1. Have the server write its log into the folder.

   Linux:

   ```bash
   chisel server --port 9000 --reverse 2>> integrations/chisel.log
   ```

   Windows. Use `cmd`, because Windows PowerShell rewrites redirected lines:

   ```bat
   cmd /c "chisel.exe server --port 9000 --reverse 2>> integrations\chisel.log"
   ```

2. Do not start it with `--backend`, which hides the health check.
3. Discovery > Tunnel tools > Connect a tool, choosing Chisel.

| Collected | From |
| --- | --- |
| Server availability and version | `/health`, `/version` |
| Clients, by user and address | log |
| Each remote: direction, listening port, protocol, destination | log |
| When each session opened, by the server's clock | log |

Limits: Chisel does not report the client's hostname, interfaces or routes, so
none are recorded. A forward to an address behind a client therefore leads
nowhere in route analysis until you record the client's interface on that
network. The client's address may be a NAT gateway, so it is shown as
evidence and not as one of the host's interfaces. If the log does not include
the server's start, sessions are recorded as unknown.

## When a tool stops answering

The first failure is shown and logged, and states are kept. After three in a
row its tunnels become unknown, because nothing vouches for them. They are not
called disconnected. Everything recovers by itself at the next good answer.
Switching a connection off or removing it does the same to its tunnels.
