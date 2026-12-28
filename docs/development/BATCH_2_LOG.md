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

## Not verified

- The rules are tested on constructed records, not against live traffic. No
  route the engine gives was compared with a real network in this batch.
- Chisel records still come from mocked replies.
