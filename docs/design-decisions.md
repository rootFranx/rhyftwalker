# Design decisions

Choices that are not obvious from the code, with their reasons. How the system
works today is described in [Architecture](architecture.md).

## Records and evidence

- **Reported and verified are different things.** A tunnel's state has the time it
  was reported and, separately, the time a tool that manages the tunnel last
  confirmed it. A person's report never sets the second.
- **Late reports are logged, not applied.** A state is only replaced by a report
  about the same time or a later one. The late one is still in the event log.
- **Events have a number, not a UUID.** Every other record has a UUID. The log is a
  sequence, and UUIDs do not order.
- **A listener is part of its tunnel.** A table of listeners would only be needed
  for one without a tunnel.
- **Equal ranges stay separate networks.** Sites often use the same private range.
  Nothing is merged by range or by address; the interface points out possible
  duplicates and the operator decides.
- **PostgreSQL only.** There is no SQLite fallback, so tests and use have the same
  behaviour.

## Discovery

- **Ordinary TCP connections only.** They need no special rights. A host counts as
  found if it accepts or refuses a connection. Open ports are kept as evidence;
  no operating system, service or role is guessed from them.
- **The scope is checked for every connection,** not only at the start. A running
  scan stops if its scope is changed or switched off.
- **The same answer from nearly a whole range is discarded** with a warning. A
  firewall or address translation is probably replying.

## Integrations

- **Read-only.** An adapter reads what a tool says about itself. Creating and
  controlling tunnels is the tool's work.
- **A tool that does not answer says nothing about its tunnels.** They become
  unknown after three failures in a row, not disconnected.
- **Chisel is read from its health check and log,** because it has no management
  API. That makes it the weaker of the two adapters.

## Live changes and alerts

- **Server-sent events and not WebSockets.** Nothing has to be sent back, and they
  are ordinary requests, so sign-in and the checks for hostile pages apply
  unchanged. They are read with `fetch`, because `EventSource` cannot send a header
  and the token must not be in an address.
- **Event numbers can appear out of order.** They are given out before the
  transaction ends. Reading "everything after the last" would lose the slower of two
  writers, so the feed waits for it. Who could still be writing is read from the
  locks on the table, which are taken before a number and released after the commit
  is visible. Transaction ids looked simpler and lost events: one that is running
  can have none yet, or one beyond a snapshot's `xmax`.
- **An alert is a row and not a notification.** There is one for each kind of trouble
  with each record. A tunnel that flaps raises the count and not the number of alerts.
- **Not being able to tell is an answer of its own.** An unknown state neither raises
  nor ends an alert about a lost tunnel.
- **A target without a tunnel needs no attention.** That is what targets look like. The
  operator says which ones matter.
- **The engagement cannot be overridden for one scan.** Correcting the record takes as
  long and leaves a trace.

## Route analysis

- **The first engine only knew hosts and tunnels.** It missed hosts on a pivot's
  own network, and took one forwarded port for access to the whole host. The
  present engine reads networks, interfaces and routing entries, and keeps being at
  a host, passing through it and reaching one port apart.
- **No scores.** Each step has a basis and an age, and a route is as good as its
  weakest step.
- **A separate simulator checks it.** It shares no code with the engine and has
  found faults that the tests had not.
- **A tunnel recorded as a port forward gives one port,** and only if *Leads to* is
  filled in. Before version 0.7.0 it made its whole target reachable. If such a
  tunnel is really a proxy, record it as SOCKS.

## Interface

- **Parallel tunnels are drawn as separate links,** each on its own arc.
- **Moving marks show recorded state, not traffic,** and the page says so.
- **Places are worked out, not simulated.** A force layout gave a different picture each
  time, moved everything when one host was added, and placed things by what balanced and
  not by what they mean. `react-force-graph-3d` was removed with it.
- **Nothing moves by itself** except the ring around an alert nobody has acknowledged.
  A flow along connected tunnels would look like traffic that was never seen.
- **Names are HTML over the canvas,** which keeps them sharp. The more important ones
  win where two would overlap.
- **From 400 objects on, thin lines are plain ones.** Wide lines took four times as
  long to draw without a graphics card.
- **The report is HTML and not PDF.** Any browser prints it, and it needs no new package.
- **Times are left out of the drawn graph.** They change when records are read again, and would
  cause the canvas to be rebuilt each time.

## Earlier records

The project was built in stages, each with its own log, after an initial design
review. This page keeps what still matters from them. The originals are in the Git
history:

```bash
git log --diff-filter=D --name-only -- docs/development docs/architecture
```
