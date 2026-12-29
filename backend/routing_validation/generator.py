"""Random networks, meant to be awkward.

Ranges overlap or are the same, tables contradict each other, listeners are on
the wrong address and records are out of date. The same seed and number always
give the same network.
"""
import ipaddress
import random

from routing_validation.records import Entry, Interface, Records, Tunnel

RANGES = ["10.1.0.0/24", "10.2.0.0/24", "10.1.0.0/24", "10.1.0.0/16", "10.3.0.0/24", "fd00:1::/64"]
PARTS = ["0.0.0.0/0", "10.1.0.0/25", "10.1.0.0/25", "10.1.0.128/25", "10.1.0.0/26", "10.1.0.0/16", "10.1.0.4/32", "10.2.0.0/30"]
KINDS = ["socks", "socks", "port_forward", "port_forward", "other", "ligolo", "ligolo", "reverse_tunnel"]


def generate(seed: int, number: int) -> tuple[Records, random.Random]:
    """A network, and the source of chance for what to ask about it."""
    chance = random.Random(f"{seed}-{number}")
    pick = chance.choice
    found = Records()
    for n in range(chance.randint(2, 5)):
        found.networks[f"n{n}"] = pick(RANGES)
    networks = list(found.networks)
    for n in range(chance.randint(3, 8)):
        found.hosts[f"h{n}"] = pick([f"h{n}"] * 9 + ["twin"])
    hosts = list(found.hosts)

    def interface(host: str, network: str) -> None:
        base = ipaddress.ip_network(found.networks[network]).network_address
        located = pick([network] * 19 + [None])
        found.interfaces.append(
            Interface(f"i{len(found.interfaces)}", host, located, str(base + pick([1, 2, 3, 4, 5, 130])), f"if-{network}", pick([False] * 3 + [True]))
        )

    for host in hosts:
        for network in chance.sample(networks, pick([0, 1, 1, 1, 2, 2])):
            for _ in range(pick([1, 1, 1, 1, 2])):
                interface(host, network)

    def address(*of: str) -> str:
        return pick([i.address for i in found.interfaces if not of or i.host in of] or ["10.1.0.2"])

    for n in range(chance.randint(2, 9)):
        source, target = chance.sample(hosts, 2)
        kind = pick(KINDS)
        tunnel = Tunnel(f"t{n}", source, target, kind, state=pick(["connected"] * 5 + ["reachable", "unknown", "disconnected"]), old=pick([False] * 3 + [True]))
        if n and pick([True] + [False] * 7):
            tunnel.needs = [pick(found.tunnels).id]
        found.tunnels.append(tunnel)
        if kind == "ligolo":
            tunnel.kind, tunnel.technology, tunnel.by_tool = "other", "ligolo", pick([True, False])
            continue
        if kind == "other":
            continue
        tunnel.port, tunnel.protocol = pick([1080, 1080, 443, 53]), "tcp"
        tunnel.listens = pick([None, "127.0.0.1", "127.0.0.1", "localhost", *["0.0.0.0"] * 3, "::", address(source), address(source), "10.99.0.1"])
        if kind != "socks":
            place = pick(["127.0.0.1", "127.0.0.1", "localhost", "", pick(hosts), "twin", address(target), address(), address()])
            place = f"[{place}]" if ":" in place else place
            protocol = pick(["", "", "/tcp", "/udp", "/udp"])
            tunnel.leads_to = pick([None] + [f"{place}:{pick([443, 1080, 1080, 53])}{protocol}"] * 6)
            tunnel.protocol = pick([protocol.strip("/") or "tcp"] * 3 + [None, "tcp", "udp"])

    # By chance alone, a forward rarely ends just where another tunnel listens.
    for tunnel in found.tunnels:
        behind = [t for t in found.tunnels if t.source == tunnel.target and t.port]
        if tunnel.leads_to and behind and chance.random() < 0.5:
            place = pick(["127.0.0.1", "localhost", address(tunnel.target or "")])
            place = f"[{place}]" if ":" in place else place
            tunnel.protocol = pick(["tcp"] * 3 + ["udp"])
            tunnel.leads_to = f"{place}:{pick(behind).port}/{tunnel.protocol}"

    for n in range(chance.randint(0, 8)):
        host, network = pick(hosts), pick(networks)
        destination = pick([found.networks[network]] * 3 + PARTS)
        entry = Entry(f"r{n}", host, destination, metric=pick([None, None, 10, 20]), old=pick([False, False, True]))
        entry.network = None if destination == "0.0.0.0/0" else pick([network, network, None])
        way = pick(["tunnel", "tunnel", "tunnel", "gateway", "gateway", "interface"])
        own = [t for t in found.tunnels if t.source == host]
        near = {i.network for i in found.interfaces if i.host == host and i.network}
        beside = [i for i in found.interfaces if i.network in near and i.host != host]
        beyond = None
        if way == "gateway" and beside and chance.random() < 0.7:
            gateway = pick(beside)
            entry.gateway, beyond = gateway.address, gateway.host
        elif way == "gateway":
            entry.gateway = address()
        elif way == "interface":
            entry.interface = f"if-{network}"
        elif own:
            tunnel = pick(own)
            entry.tunnel, entry.interface, beyond = tunnel.id, "tun", tunnel.target
        else:
            continue
        behind_it = [i.network for i in found.interfaces if i.host == beyond and i.network]
        if behind_it and chance.random() < 0.7:
            # Most tables do lead somewhere.
            entry.network = pick(behind_it)
            entry.destination = found.networks[entry.network or ""]
        found.entries.append(entry)
    # Chosen apart from the rest, so that every other part of a network stays what it was.
    apart = random.Random(f"{seed}-{number}-protocols")
    for entry in found.entries:
        entry.protocol = apart.choice([None] * 6 + ["tcp", "udp"])
    return found, chance


def asked_from(records: Records, chance: random.Random) -> str:
    """A host to ask about, mostly one that has somewhere to go."""
    starting = [t.source for t in records.tunnels] + [e.host for e in records.entries]
    return chance.choice(chance.choice([starting, starting, starting, []]) or list(records.hosts))
