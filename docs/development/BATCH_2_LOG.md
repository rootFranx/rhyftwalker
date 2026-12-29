# Batch 2: network-aware route intelligence

How the engine reasons, and what it does not claim, is in `docs/routing.md`.
This is why it was built and what changed.

## What was wrong

The route engine built its graph from hosts and tunnels only. Networks,
interfaces and routing entries were recorded and drawn, but never read. So:

- a host on the same network as a pivot could not be reached;
- a forwarded port counted as access to its whole target host, and onwards;
- a Ligolo-ng tunnel counted as access without any route into it;
- a stale tunnel counted like a fresh one;
- "no path" was the only explanation there was.

## What changed

- `app/routing` replaces `app/graph/builder.py`, `app/intelligence/route_engine.py`
  and `app/intelligence/spof.py`. Their tests are ported to
  `tests/test_routing.py`. One expectation changed on purpose: parallel tunnels
  are separate routes now, where only the cheapest was listed before.
- `GET /routes/trace` and `GET /routes/reach` are new. The four older endpoints
  keep their form and answer from the new engine, so their results differ.
- Tunnels have `listener_address` and `forwards_to`. Without them a forwarded
  port could not be told from access to a host. Migration `0004_tunnel_reach`
  adds the two columns and fills them from evidence already collected by
  Ligolo-ng and Chisel. It changes nothing else.
- Route Intelligence finds a destination by name, address or range, lists what
  can be reached, explains each step, and shows blocked routes with what blocks
  them. The topology draws the same routes over networks and routing entries.

## Existing records

A tunnel entered by hand as a port forward used to make its target reachable.
It now gives one port, and only if *Leads to* is filled in. If such a tunnel is
really a proxy, record it as SOCKS.

The browser suite's sample data had three tunnels of that kind, which are SOCKS
now, because its routes were meant to pass through them.

## Corrections after the pre-merge review

The review found eight mistakes. Each has tests in `tests/test_routing_validity.py`
that fail on the first version.

1. UDP forwards behind a SOCKS hop counted as routes. Positions now carry the
   protocol that is left.
2. A forward was followed into any tunnel with the right port. Protocol and
   listener address have to match too.
3. A listener on one address counted as open on all of them.
4. A network counted as reached when part of it was routed elsewhere.
   `regions.py` looks at each part.
5. The Hosts page added uncertain and single-port hosts to those reached.
   Overview and Route Intelligence did the same. All three now count only
   complete routes and list the other kinds apart.
6. Routes were limited in number before those for the wrong protocol were left
   out.
7. `/routes/trace` left out routes that pass a host twice, `/routes/reach` did not.
8. A short doubtful route could come before a long certain one.

A packet simulator that shares no code with the engine was then compared with it
on random networks. It found more, which are corrected and tested as well: UDP
through a routing entry into a SOCKS tunnel, an address taken by a wider entry
than its own, a pivot's own address missed or taken as current when out of date,
an old address spoiling a current one on the same network, a silent choice
between two networks for one gateway, detours listed as routes of their own, and
the wrong port named at the end of a chain.

The simulator is now part of the repository, rewritten to interpret every record
by itself: `docs/routing-validation.md`. It found two more small differences.
One is corrected: a route to a part of a network now names the equal entries its
host has for that part. The other is listed there and left as it is.

`/routes/reach` has one new field, `certain`. There is no migration.

## Not verified

- The rules are tested on constructed records, not against live traffic. No
  route the engine gives was compared with a real network in this batch.
- Chisel records still come from mocked replies.
