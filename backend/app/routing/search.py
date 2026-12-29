"""The best ways through what was explored.

Ties are broken by the order in which moves were found, which follows the order
in which records were made, so the same records always give the same answer.
"""
import heapq
from collections import defaultdict, deque
from collections.abc import Callable, Iterable
from typing import Optional

from app.routing.explore import START, Explored, Move, Node

#: Partial routes looked at before giving up on finding more alternatives. Only
#: networks where nearly everything reaches everything else come close.
_LIMIT = 20_000


def distances_to(explored: Explored, goals: Iterable[Node]) -> dict[Node, int]:
    """How far each position is from the nearest goal."""
    back: dict[Node, list[Move]] = defaultdict(list)
    for moves in explored.moves.values():
        for move in moves:
            back[move.target].append(move)
    left: dict[Node, int] = {}
    queue = [(0, n, goal) for n, goal in enumerate(goals)]
    heapq.heapify(queue)
    order = len(queue)
    while queue:
        cost, _, node = heapq.heappop(queue)
        if node in left:
            continue
        left[node] = cost
        for move in back.get(node, ()):
            if move.source not in left:
                order += 1
                heapq.heappush(queue, (cost + move.cost, order, move.source))
    return left


def signature(path: Iterable[Move]) -> tuple[object, ...]:
    """What makes a route its own: two tunnels between the same hosts give two routes."""
    return tuple(
        (m.kind, m.host, m.to_host, m.network, m.tunnel and m.tunnel.id, m.entry and m.entry.id) for m in path if m.kind
    )


def best_routes(
    explored: Explored, goals: list[Node], count: int, *, blocked: bool = False, limit: int = _LIMIT,
    avoid: frozenset[object] = frozenset(), accept: Optional[Callable[[list[Move]], bool]] = None,
) -> list[list[Move]]:
    """Up to `count` different routes, best first, none going round in a circle.

    A route is never in the same place twice. It can pass a host twice, since
    that a gateway passed something on says nothing about a proxy that comes out
    there later. But once connections can be opened from a host, coming back to
    it opens nothing new, so such detours are left out. Whatever can be reached
    at all is reached without them, so this never hides a destination.

    Partial routes are taken up in order of what they will cost in the end,
    which is known exactly, so no time goes into ones that lead nowhere. With
    `blocked`, only those that something stands in the way of. It
    starts at no host in `avoid`, and comes back to no network in it. `accept`
    has the last word on a route, before it counts towards `count`.
    """
    left = distances_to(explored, goals)
    if START not in left:
        return []
    wanted = set(goals)
    found: list[list[Move]] = []
    seen: set[tuple[object, ...]] = set()
    #: expected total, steps still to go first, order found, position, moves, cost, places so far
    queue: list[tuple[int, int, int, Node, tuple[Move, ...], int, frozenset[Node]]]
    queue = [(left[START], 0, 0, START, (), 0, frozenset())]
    order = 0
    for _ in range(limit):
        if not queue or len(found) == count:
            break
        _, _, _, node, moves, cost, passed = heapq.heappop(queue)
        if node in wanted:
            mark = signature(moves)
            if mark not in seen and any(m.block for m in moves) == blocked and (accept is None or accept(list(moves))):
                seen.add(mark)
                found.append(list(moves))
            continue
        for move in explored.moves.get(node, ()):
            if move.target not in left:
                continue
            target = move.target
            # Starting on a network is the point of asking about it. Coming back to it is not.
            detour = target[0] == ("at" if node == START else "on") and target[1] in avoid
            if detour or _place(target) in passed or _pointless(move, passed):
                continue
            order += 1
            total = cost + move.cost
            heapq.heappush(
                queue,
                (
                    total + left[target], -len(moves), order, target, (*moves, move), total, passed | {_place(target)},
                ),
            )  # fmt: skip
    return found


def _place(node: Node) -> Node:
    """A position without the protocol left there. Coming back with less of a choice is still coming back."""
    return node if node[0] == "port" else node[:-1]


def _pointless(move: Move, passed: frozenset[Node]) -> bool:
    """Coming back to a host that connections can already be opened from, or that was already reached.

    Being let through it by a route recorded elsewhere is the exception: that
    route can say what lies behind the host when its own records do not.
    """
    source, target = move.source, move.target
    if source[0] == "through" and ("at", source[1]) in passed:
        return move.kind != "beyond"
    if target[0] == "arrived" and any(p[:2] == ("facing", target[1]) for p in passed):
        return True
    if move.to_host is None or ("at", move.to_host) not in passed:
        return False
    return target[0] != "through" or target[3] is None


def tree(explored: Explored) -> dict[Node, Optional[Move]]:
    """The best move into every position that can be reached.

    Ways to only a part of a network are left out: that part is a place of its
    own, so nothing is missed, and nothing is taken to be more than it is.
    """
    into: dict[Node, Optional[Move]] = {}
    queue: list[tuple[int, int, Node, Optional[Move]]] = [(0, 0, START, None)]
    order = 0
    while queue:
        cost, _, node, by = heapq.heappop(queue)
        if node in into:
            continue
        into[node] = by
        for move in explored.moves.get(node, ()):
            if move.target not in into and move.part is None:
                order += 1
                heapq.heappush(queue, (cost + move.cost, order, move.target, move))
    return into


def path_to(into: dict[Node, Optional[Move]], node: Node) -> list[Move]:
    path: list[Move] = []
    while (move := into[node]) is not None:
        path.append(move)
        node = move.source
    return path[::-1]


def reached_without(explored: Explored, avoid: Callable[[Move], bool]) -> set[Node]:
    seen = {START}
    queue = deque([START])
    while queue:
        for move in explored.moves.get(queue.popleft(), ()):
            if move.target not in seen and move.part is None and not avoid(move):
                seen.add(move.target)
                queue.append(move.target)
    return seen
