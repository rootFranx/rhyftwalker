# How routes are worked out

RHYFTWALKER answers "how can I get from here to there?" from what is recorded.
It sends nothing. An answer is a conclusion from the records, never a test, and
each step names the records it rests on.

## What takes part

| Recorded | Used as |
| --- | --- |
| Host, with interfaces | Where a route passes, and which networks it is attached to |
| Network | A place of its own, known by its record and never by its range |
| Routing entry | Where a host sends a range: a gateway, an interface or a tunnel |
| Tunnel | A way from its source to its target, limited by its kind |
| Dependency | Doubt about a tunnel whose carrier is down |

Rejected records are left out. The code is in `backend/app/routing`. An
independent simulator checks it: [routing-validation.md](routing-validation.md).

## Being there, passing through, and being reached

These are different, and mixing them up is how a tool claims too much:

- **At a host**: connections can be opened from it. A SOCKS proxy's far end
  gives this, and so does the starting host.
- **Through a host**: only packets already addressed to one range pass, by that
  host's own routing table. A route into a Ligolo-ng tunnel or to a gateway
  gives this.
- **Reached**: a host answers at its address. This says nothing about using it
  to go further. A server on two networks is not a router because it is there.
- **One port**: what a forward gives, and nothing else.

## What each tunnel carries

| Tunnel | Carries |
| --- | --- |
| SOCKS | TCP to anything its far end can reach, for programs that use the proxy |
| Ligolo-ng agent tunnel | Any address routed into it on the proxy's host. Without a recorded route, nothing beyond the agent |
| Port forward, reverse tunnel, Ligolo-ng listener | One port, to the place in *Leads to* |
| Other | Only what the routes recorded into it say. Its far end is uncertain |

A forward whose *Leads to* is empty reaches "a port nobody recorded" on its
target and is used for nothing else.

The protocol holds for the whole route. Behind a SOCKS hop only TCP is left, also
when a routing entry leads into the proxy, and behind a forward only that
forward's protocol. A UDP forward behind a SOCKS hop is therefore no route. A
forward recorded as listening for one protocol and leading to the other is not
used until the record is corrected.

## Where a tunnel listens

A tunnel is entered on its source host. From there it can always be used. For a
connection from anywhere else, the address it listens on decides:

| Listens on | Open to |
| --- | --- |
| `0.0.0.0` | Any IPv4 address of the host that a route leads to |
| `::` | Any address of the host. IPv4 is included, as is usual |
| One address | Routes that lead to that very address. Reaching the host at another one is not enough |
| A loopback address | The host itself |
| An address its host is not recorded to have, or a name | Uncertain |
| Not recorded | No other machine |

A forward that comes out on a host is followed into another tunnel only if that
tunnel listens there on the same port, for the same protocol, at the address the
forward leads to. If only the listener's address is missing, and the forward
leads to the host itself, the route is uncertain.

A Ligolo-ng tunnel entered by hand, with no route into it, is assumed to have
one and is marked uncertain; *Record the route into it* settles that. One reported by Ligolo-ng is not: Ligolo-ng reports
its routes, so a missing one is missing.

## Routing tables

A route can be reported by a source or recorded by hand, and both are read the same
way. It can be marked as letting through only TCP or only UDP. The other then does
not get past it, and does not fall back to a wider route: the machine would still
send it there.

Each host's table is read the way the machine reads it: the most specific entry
that covers the range, then the network the host is on, then the lowest metric.
If entries are still equal, all are kept, and the route names them and says that
the choice is not recorded. The same goes for a route to a part of a network that
has equal entries of its own.

A table can send part of a network elsewhere. Each such part is then looked at by
itself. The network is reached only if every part of it is, *partly* reached if
some are and others are not, and uncertain if all have a route but not all for
certain. An address in it gets the answer of its own part. A route that does not
lead to all of the network says what it leaves out.

A gateway has to be on a network the host is attached to. If a recorded host has
the gateway's address, its table decides what follows, and the assumption that
it forwards packets is stated. If the host is on several equal networks that
could have the gateway, the route is uncertain.

## Overlapping ranges

Two networks with one range stay two networks. A host sends a range to whichever
one *it* is attached to or has a route for, so `10.5.0.0/24` behind one pivot is
never taken for `10.5.0.0/24` behind another. If the entry leads to the wrong
one, the answer says so.

An address, a range or a name can fit several records. Every meaning is
answered, and none is chosen.

## Results

| Result | Means |
| --- | --- |
| Route recorded | Every step is on record, and nothing recorded speaks against it |
| Uncertain | A step is stale or inferred, a tunnel is not known to be up, or an address belongs to no recorded host |
| Part of it | Only part of the network is covered |
| Single port | Only the listed forwarded ports get there. If the way to one is in doubt, that is said with it |
| No route | With the reasons: what is down, missing, misdirected or not recorded |

Disconnected tunnels are never used. They are used to look for routes that would
exist if one thing were put right, which are listed as *blocked*.

## How far to trust a step

There are no scores. Every step has a basis and an age, and a route is as good
as its weakest step.

| Basis | Means |
| --- | --- |
| Confirmed by its tool | The tool that carries the tunnel said it was up in the last 5 minutes. It does not mean that traffic to the destination was seen |
| Reported by a tool | An integration or a collector said so |
| Entered by hand | An operator recorded it, or was the last to report the state |
| Inferred | Follows from other records, but no record says it |
| Not known | Nothing says |

A tunnel's state counts as current for 15 minutes, is getting old after that,
and is out of date after 24 hours or once its source has lost it. Interfaces and
routing entries reported by a tool are out of date after 24 hours. What was
entered by hand carries its date and does not go out of date, because nothing
rechecks it. The limits are in `backend/app/routing/policy.py`.

Routes are ordered by one rule everywhere. One without any doubt comes before
every one with a doubt, however long it is. Among doubtful ones, a stale record
weighs less than an inferred step, and that less than a tunnel that may be down.
Shorter ones come first after that. For a network, a route to all of it comes
before one to a part. The result for a destination is that of its best route, or
for a network that of all its parts together. If a port is asked for, a forward
to that port counts as much as a route to the host. `total_cost` in the older
endpoints is that ordering and nothing more: a million and more means doubt.

## Passing a host twice

A route can pass a host twice, if it can do more there the second time: a gateway
passes packets on to a proxy whose far end is that gateway, or an open port
leads to a proxy that comes out on the same host. A circle is something else. A
route is never in the same place twice, not even with a protocol less, and does
not come back to a host it could already open connections from. The one exception
is a routing entry recorded elsewhere that shows what lies behind such a host
when its own records do not.

## Limits

- Firewalls, access lists, NAT and missing return routes are not modelled.
  "Route recorded" means that nothing recorded stands in the way.
- UDP through SOCKS is not claimed, since it depends on the server and program.
- A forward to a name instead of an address is followed only if exactly one
  recorded host has that name.
- From a network, routes start at the hosts recorded on it, as if one of them
  were used. The first step names it.
- A listener on `::` is taken to accept IPv4. Some systems are set not to.
- A tunnel's listener address is compared as it is recorded. Address translation
  in front of it is not known.
- Which of a host's networks a new connection leaves by is taken from its
  routing table. Policy routing and network namespaces are not known.

## Speed

`backend/benchmarks/routes.py` measures the API, database included. Median
milliseconds, on the developer's machine in Docker with an in-memory database.
"First" follows a change to a record; "repeated" does not.

| 1,000 hosts, 40 pivots | Before | First | Repeated |
| --- | --- | --- | --- |
| Reachable hosts | 20 | 46 | 13 |
| Five routes to one host | 21 | 47 | 13 |
| Weak points towards every host | 1391 | 52 | 19 |
| Every host and network, with evidence | none | 54 | 20 |
| Explained routes to one host | none | 53 | 20 |

The first engine found 36 of the 999 hosts, because it did not know what
networks its pivots were on. The quick questions take longer than before after a
change, because there is far more to read.

Two harder cases, first and repeated:

| | 1,000 hosts, 250 pivots on one range, three tunnels each | 5,000 hosts |
| --- | --- | --- |
| Every host and network, with evidence | 215 / 155 | 291 / 69 |
| Explained routes to one host | 456 / 337 | 331 / 149 |
| Explained dead end | 433 / 386 | 314 / 86 |
| Weak points towards every host | 366 / 317 | 355 / 121 |

Records are read once and kept until any of them changes. The interface asks
again when a record it has read is different, or after a minute, because records
also grow old. It does not ask at every refresh.
