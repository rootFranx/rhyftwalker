"""The network as a picture that fits on paper.

Networks are boxes with their hosts inside, ordered from left to right by how
many steps they are from where the operator starts. Tunnels run between hosts
and carry the number they have in the table of tunnels.
"""
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Optional

from app.models.host import Host, HostRole
from app.models.tunnel import Tunnel, TunnelState
from app.reporting.markup import Html, join, tag
from app.reporting.records import Records

CELL, CELL_HEIGHT, GAP = 158, 34, 8
PAD, HEAD = 12, 40
BETWEEN, UNDER, MARGIN = 120, 26, 24
#: Hosts drawn in one network. Those with a tunnel are always drawn.
SHOWN = 12
#: Networks drawn at all. A page cannot hold more and stay readable.
BOXES = 40
ROLE = {HostRole.OPERATOR: "start", HostRole.PIVOT: "pivot"}

Node = tuple[str, uuid.UUID]
Point = tuple[float, float]


@dataclass
class Box:
    """A network, or the hosts of one step that are on no recorded network."""

    title: str
    subtitle: str
    step: int
    hosts: list[Host] = field(default_factory=list)
    network: Optional[uuid.UUID] = None
    hidden: int = 0
    x: float = 0
    y: float = 0

    @property
    def columns(self) -> int:
        return 2 if len(self.hosts) > 6 else 1

    @property
    def width(self) -> float:
        return self.columns * CELL + (self.columns - 1) * GAP + 2 * PAD

    @property
    def height(self) -> float:
        rows = -(-len(self.hosts) // self.columns)
        return HEAD + rows * (CELL_HEIGHT + GAP) + (16 if self.hidden else 0) + PAD - GAP / 2

    def place_of(self, index: int) -> tuple[float, float]:
        row, column = divmod(index, self.columns)
        return self.x + PAD + column * (CELL + GAP), self.y + HEAD + row * (CELL_HEIGHT + GAP)


@dataclass
class Drawing:
    svg: Html
    hosts_hidden: int
    networks_hidden: int


def tunnel_numbers(records: Records) -> dict[uuid.UUID, str]:
    return {id_: f"T{n}" for n, id_ in enumerate(records.tunnels, 1)}


def _steps(records: Records, starts: list[uuid.UUID]) -> dict[Node, int]:
    """How far everything is from the start, over tunnels and shared networks alike."""
    near: dict[Node, list[Node]] = defaultdict(list)
    pairs: list[tuple[Node, Node]] = [
        (("host", i.host_id), ("network", i.network_id)) for i in records.interfaces.values() if i.network_id in records.networks
    ]
    pairs += [(("host", t.source_host_id), ("host", t.target_host_id)) for t in records.tunnels.values() if t.target_host_id]
    for a, b in pairs:
        near[a].append(b)
        near[b].append(a)
    found: dict[Node, int] = {("host", id_): 0 for id_ in starts}
    queue = deque(found)
    while queue:
        node = queue.popleft()
        for other in near[node]:
            if other not in found:
                found[other] = found[node] + 1
                queue.append(other)
    return found


def _boxes(records: Records, starts: list[uuid.UUID]) -> tuple[list[Box], dict[uuid.UUID, set[uuid.UUID]]]:
    steps = _steps(records, starts)
    far = max(steps.values(), default=0) + 1
    on: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for item in records.interfaces.values():
        if item.network_id in records.networks:
            on[item.host_id].add(item.network_id)
    boxes = {
        id_: Box(n.label or n.cidr, n.cidr if n.label else "", steps.get(("network", id_), far), network=id_)
        for id_, n in records.networks.items()
    }
    loose: dict[int, Box] = {}
    order = list(records.networks)
    for host in records.hosts.values():
        if on[host.id]:
            # Drawn once, on the network nearest to the start. Lines lead to its others.
            home = min(on[host.id], key=lambda id_: (boxes[id_].step, order.index(id_)))
            boxes[home].hosts.append(host)
        else:
            step = steps.get(("host", host.id), far)
            loose.setdefault(step, Box("No network recorded", "", step)).hosts.append(host)
    return [*loose.values(), *boxes.values()], on


def draw(records: Records, starts: list[uuid.UUID]) -> Drawing:
    boxes, on = _boxes(records, starts)
    ends = {id_ for t in records.tunnels.values() for id_ in (t.source_host_id, t.target_host_id) if id_}

    def weight(host: Host) -> tuple[bool, bool, bool, bool, str]:
        return (host.primary_role is not HostRole.OPERATOR, host.id not in ends, len(on[host.id]) < 2, not host.is_important, records.host_name(host.id))

    busy = [box for box in boxes if any(host.id in ends or host.is_important for host in box.hosts) or box.network is None]
    rest = sorted((box for box in boxes if box not in busy), key=lambda box: (box.step, -len(box.hosts)))
    kept = busy + rest[: max(0, BOXES - len(busy))]
    for box in kept:
        box.hosts.sort(key=weight)
        limit = max(SHOWN, sum(1 for host in box.hosts if host.id in ends))
        box.hidden, box.hosts = max(0, len(box.hosts) - limit), box.hosts[:limit]

    columns: dict[int, list[Box]] = defaultdict(list)
    for box in kept:
        columns[box.step].append(box)
    tallest = max((sum(b.height + UNDER for b in column) - UNDER for column in columns.values()), default=0)
    x: float = MARGIN
    for step in sorted(columns):
        y = MARGIN + (tallest - (sum(b.height + UNDER for b in columns[step]) - UNDER)) / 2
        for box in columns[step]:
            box.x, box.y = x, y
            y += box.height + UNDER
        x += max(b.width for b in columns[step]) + BETWEEN
    width, height = max(x - BETWEEN + MARGIN + 40, 200), tallest + 2 * MARGIN

    place = {host.id: box.place_of(n) for box in kept for n, host in enumerate(box.hosts)}
    by_network = {box.network: box for box in kept if box.network}
    parts: list[Html] = [_box(box) for box in kept]
    for id_, (hx, hy) in place.items():
        for network in sorted(on[id_], key=str):
            target = by_network.get(network)
            if target and not (target.x <= hx <= target.x + target.width and target.y <= hy <= target.y + target.height):
                parts.append(_attachment(hx, hy, target))
    numbers = tunnel_numbers(records)
    lanes: dict[frozenset[Optional[uuid.UUID]], int] = defaultdict(int)
    signs: list[Html] = []
    taken: list[Point] = []
    for tunnel in records.tunnels.values():
        key = frozenset((tunnel.source_host_id, tunnel.target_host_id))
        line, curve = _tunnel(tunnel, place, lanes[key])
        lanes[key] += 1
        parts.append(line)
        at = _free(curve, taken, place)
        taken.append(at)
        signs.append(_sign(numbers[tunnel.id], tunnel, at))
    addresses = {id_: [i.ip_address for i in items] for id_, items in records.interfaces_of().items()}
    parts += [_host(records.host_name(host.id), host, addresses.get(host.id, []), *place[host.id]) for box in kept for host in box.hosts]
    svg = tag(
        "svg", tag("title", "Recorded networks, hosts and tunnels"), *parts, *signs, viewBox=f"0 0 {width:.0f} {height:.0f}",
        role="img", class_="drawing", style=f"max-width:{width:.0f}px", xmlns="http://www.w3.org/2000/svg",
    )  # fmt: skip
    return Drawing(svg, sum(box.hidden for box in kept), len(boxes) - len(kept))


def _clip(text: str, length: int) -> str:
    return text if len(text) <= length else text[: length - 1] + "…"


def _text(content: str, x: float, y: float, class_: str, length: int = 40) -> Html:
    return tag("text", _clip(content, length), x=f"{x:.1f}", y=f"{y:.1f}", class_=class_)


def _box(box: Box) -> Html:
    length = 24 * box.columns
    parts = [
        tag("rect", x=f"{box.x:.1f}", y=f"{box.y:.1f}", width=f"{box.width:.1f}", height=f"{box.height:.1f}", class_="net" if box.network else "net loose"),
        _text(box.title, box.x + PAD, box.y + 17, "net-name", length),
        _text(box.subtitle, box.x + PAD, box.y + 31, "small", length),
    ]
    if box.hidden:
        parts.append(_text(f"and {box.hidden} more", box.x + PAD, box.y + box.height - 9, "small"))
    return join(parts)


def _host(name: str, host: Host, addresses: list[str], x: float, y: float) -> Html:
    role = ROLE.get(host.primary_role, "")
    line = " · ".join([*([role] if role else []), *addresses[:1], *([f"+{len(addresses) - 1}"] if len(addresses) > 1 else [])])
    return tag(
        "g", tag("title", f"{name}: {', '.join(addresses) or 'no address recorded'}"),
        tag("rect", x=f"{x:.1f}", y=f"{y:.1f}", width=CELL, height=CELL_HEIGHT, class_=f"host {role} {'important' if host.is_important else ''}".strip()),
        _text(name, x + 8, y + 14, "host-name", 22), _text(line, x + 8, y + 27, "small", 27),
    )  # fmt: skip


def _attachment(x: float, y: float, box: Box) -> Html:
    """From a host to another network it is on."""
    right = box.x > x
    sx, sy = x + (CELL if right else 0), y + CELL_HEIGHT / 2
    ex, ey = (box.x if right else box.x + box.width), box.y + 20
    middle = (sx + ex) / 2
    return tag("path", d=f"M{sx:.1f} {sy:.1f}C{middle:.1f} {sy:.1f} {middle:.1f} {ey:.1f} {ex:.1f} {ey:.1f}", class_="attached")


def _tunnel(tunnel: Tunnel, place: dict[uuid.UUID, Point], lane: int) -> tuple[Html, list[Point]]:
    """The line, and the four points of its curve."""
    x, y = place[tunnel.source_host_id]
    # Parallel tunnels leave and arrive a little apart, so each can be followed.
    shift = ((lane + 1) // 2) * 7 * (1 if lane % 2 else -1)
    sy = y + CELL_HEIGHT / 2 + shift
    if tunnel.target_host_id is None:
        # It leads nowhere yet. To the left if another host stands to the right.
        start, end = (x, x - 40) if (x + CELL + GAP, y) in place.values() else (x + CELL, x + CELL + 40)
        curve = [(start, sy), (start, sy), (end, sy), (end, sy)]
    else:
        tx, ty = place[tunnel.target_host_id]
        ty += CELL_HEIGHT / 2 + shift
        if abs(tx - x) < CELL:
            out = 46 + abs(sy - ty) * 0.12 + lane * 14
            curve = [(x + CELL, sy), (x + CELL + out, sy), (tx + CELL + out, ty), (tx + CELL, ty)]
        else:
            x1, x2 = (x + CELL, tx) if tx > x else (x, tx + CELL)
            bend = (x2 - x1) * 0.45
            curve = [(x1, sy), (x1 + bend, sy), (x2 - bend, ty), (x2, ty)]
    (ax, ay), *others = curve
    path = f"M{ax:.1f} {ay:.1f}C" + " ".join(f"{px:.1f} {py:.1f}" for px, py in others)
    return tag("path", d=path, class_=f"tunnel {tunnel.state.value}"), curve


def _free(curve: list[Point], taken: list[Point], place: dict[uuid.UUID, Point]) -> Point:
    """Where on a line its number covers neither another number nor a host. The middle if possible."""
    if curve[0] == curve[1]:
        return curve[3]

    def on(t: float) -> Point:
        weights = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t**3)
        return sum(w * p[0] for w, p in zip(weights, curve)), sum(w * p[1] for w, p in zip(weights, curve))

    def covers(at: Point) -> int:
        x, y = at
        near = sum(1 for a, b in taken if (a - x) ** 2 + (b - y) ** 2 < 21**2)
        return near + sum(1 for hx, hy in place.values() if hx - 10 < x < hx + CELL + 10 and hy - 10 < y < hy + CELL_HEIGHT + 10)

    return min((on(0.5 + side * step / 20) for step in range(9) for side in (1, -1)), key=covers)


def _sign(number: str, tunnel: Tunnel, at: Point) -> Html:
    return tag(
        "g", tag("circle", cx=f"{at[0]:.1f}", cy=f"{at[1]:.1f}", r=9.5, class_=f"sign {tunnel.state.value}"),
        tag("text", number, x=f"{at[0]:.1f}", y=f"{at[1] + 3:.1f}", class_="number"),
    )  # fmt: skip


#: Dashes as well as colours, so that it can be read in black and white.
STATES = {
    TunnelState.CONNECTED: "connected",
    TunnelState.REACHABLE: "reachable",
    TunnelState.UNKNOWN: "unknown",
    TunnelState.DISCONNECTED: "disconnected",
}


def legend() -> Html:
    lines = [
        tag("li", tag("svg", tag("path", d="M1 6H33", class_=f"tunnel {name}"), viewBox="0 0 34 12", width=34, height=12, aria_hidden="true"), f"{name} tunnel")
        for name in STATES.values()
    ]
    lines.append(tag("li", tag("svg", tag("path", d="M1 6H33", class_="attached"), viewBox="0 0 34 12", width=34, height=12, aria_hidden="true"), "also on that network"))
    return tag("ul", *lines, class_="legend")
