# Checking the route engine

The route engine is compared with a small packet simulator that shares no code
with it. Both get the same records and the same questions. Where their answers
differ, one of them is wrong.

It is a tool for developers. It lives in `backend/routing_validation`, needs
nothing beyond the standard library, and is not part of the deployed image. It
opens no connections and reads no database.

## Commands

The short comparison is part of every backend test run. By itself:

```powershell
docker compose -f infrastructure/docker/docker-compose.test.yml run --rm --build --no-deps tests pytest -q tests/test_routing_validation.py
```

The extended one asks about 100,000 questions on 2,500 random networks, and takes
one to two minutes:

```powershell
docker compose -f infrastructure/docker/docker-compose.test.yml run --rm --build --no-deps tests python -m routing_validation
```

| Option | Meaning |
| --- | --- |
| `--seed 7` | Other networks. The same seed always gives the same ones |
| `--networks 10000` | More of them |
| `--only 271` | One network of the seed, with everything about it |
| `--details 10` | Explain more of the differences |
| `--jobs 2` | Fewer processes at once. The default is at most 4 |

It ends with 1 if there is a new difference or a hand-made network is answered
wrongly, and with 0 otherwise.

Run it with a few seeds after any change to `backend/app/routing`.

## When they differ

Each difference comes with the smallest network found that still shows it, as
JSON, then the engine's routes, and what the simulator did step by step.
`Records.from_json` turns the JSON back into records for a regression test.

Work out by hand which side is right. If it is the engine, add a test to
`tests/test_routing_validity.py`. If it is the simulator, add the network to
`scenarios.py`. Never copy the engine's rule into the simulator to make them
agree: that ends its use.

## How the simulator works

The engine searches a graph of positions for the best routes over whole ranges.
The simulator has no routes, costs, ranges or ranking. It takes one connection,
to one address, with one protocol:

1. From each host that connections can be opened from, it sends one to every
   address at which an answer can change: both sides of the edge of every
   recorded range, and every recorded address.
2. At each host on the way it looks up the table: own networks first, then the
   longest match, then the lowest metric.
3. Where the connection lands, it sees which host answers and which tunnels
   listen there. What that opens is used in turn, until nothing new turns up.

It does this twice: with everything that may work, and with only what nothing
recorded puts in doubt. Reached in both is `reachable`, only in the first is
`uncertain`, in neither is `unreachable`. A network is `partial` when some of
those addresses are reached and others are not.

A route is checked by itself: the simulator may use only the hosts and tunnels
that the route names, and has to get there.

| Compared | |
| --- | --- |
| From a host | Every host, network and one address of each, with and without a port, for TCP and UDP |
| From a network | Every host and network |
| Each route | Works by itself, no circles, certain ones first, what it carries |
| Lists | Hosts reached, open ports, whether each is certain |
| Losses | What is lost with each host and each tunnel |

## Independence

| File | |
| --- | --- |
| `records.py` | Plain values, as recorded |
| `simulator.py` | The simulator |
| `expected.py` | Its two runs, as answers |
| `scenarios.py` | Networks with answers worked out by hand |
| `generator.py` | Random networks |
| `compare.py` | Asks both, and reports differences |
| `engine.py` | Gives the records to the application |
| `__main__.py` | The extended command |

Only the last two import the application, and a test keeps it so. The simulator
reads forwards and listener addresses itself, and decides itself what a tunnel
carries and what is out of date.

## That it finds faults

- The hand-made networks include every finding of the Batch 2 review about
  routes, with the wrong answers that the engine of commit `0f68a65` gave.
  The code and older commit messages call it `ad2a829`, its name before the
  author address in the history was replaced.
- Eight faults of that engine are put back into the present one, one at a time.
  The random networks have to show each.

To run it on the old engine itself, which must fail:

```powershell
git archive -o "$env:TEMP\old-engine.tar" 0f68a65 backend/app
```

```powershell
New-Item -ItemType Directory -Force "$env:TEMP\old-engine"
```

```powershell
tar -xf "$env:TEMP\old-engine.tar" -C "$env:TEMP\old-engine"
```

```powershell
docker compose -f infrastructure/docker/docker-compose.test.yml run --rm --no-deps -v "$env:TEMP\old-engine\backend\app:/app/app:ro" tests python -m routing_validation --networks 500
```

## Known differences

One is understood and was left as it is. It is counted apart, does not fail a
run, and a test fails once it is gone.

- **A port at an address without a network.** One host has the same address
  twice, once without a network. A port open at the first is also shown for the
  second. The records do not tell which is right.

It is rare: one in thousands of networks.

A second one was a fault of the engine and is corrected: a route to a part of a
network did not say that its host has equal entries for that part.

## Limits

- Agreement is no proof. Both sides follow the rules in `docs/routing.md`, and
  were written by the same author. A rule that is wrong there is wrong in both.
  That has happened: neither noticed at first that a route into a SOCKS tunnel
  does not carry UDP.
- Nothing is compared with real traffic. Whether firewalls, address translation,
  policy routing or missing return routes stop a connection is not looked at.
- Random networks have up to 8 hosts, 5 networks, 9 tunnels and 8 routing
  entries. Speed and size are the matter of `backend/benchmarks/routes.py`.
- Records are either current or three days old. The age at which a record stops
  being current, and a state reported as stale, are tested elsewhere.
- Some faults are rare. Of 700 networks, one shows that an old address of a pivot
  is taken as current. One seed that passes says less than several.
- Texts are not compared, nor the order of routes beyond certain ones first, nor
  the routes that are shown as unavailable.
- Loading from the database is left out. `tests/test_routing_api.py` covers it.
