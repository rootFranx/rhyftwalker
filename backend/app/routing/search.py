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


def distances_to(explored: Explored, goals: Iterable[Node]) -> dict[Node, float]:
    """How far each position is from the nearest goal."""
    back: dict[Node, list[Move]] = defaultdict(list)
    for moves in explored.moves.values():
        for move in moves:
            back[move.target].append(move)
    left: dict[Node, float] = {}
    queue = [(0.0, n, goal) for n, goal in enumerate(goals)]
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
    avoid: frozenset[object] = frozenset(),
) -> list[list[Move]]:
    """Up to `count` different routes, best first, none passing one host twice.

    Partial routes are taken up in order of what they will cost in the end,
    which is known exactly, so no time goes into ones that lead nowhere. With
    `blocked`, only those that something stands in the way of. It
    starts at no host in `avoid`, and comes back to no network in it.
    """
    left = distances_to(explored, goals)
    if START not in left:
        return []
    wanted = set(goals)
    found: list[list[Move]] = []
    seen: set[tuple[object, ...]] = set()
    #: expected total, steps still to go first, order found, position, moves, cost, hosts passed
    queue: list[tuple[float, int, int, Node, tuple[Move, ...], float, frozenset[object]]]
    queue = [(left[START], 0, 0, START, (), 0.0, frozenset())]
    order = 0
    for _ in range(limit):
        if not queue or len(found) == count:
            break
        _, _, _, node, moves, cost, passed = heapq.heappop(queue)
        if node in wanted:
            mark = signature(moves)
            if mark not in seen and any(m.block for m in moves) == blocked:
                seen.add(mark)
                found.append(list(moves))
            continue
        for move in explored.moves.get(node, ()):
            if move.target not in left:
                continue
            place = _place(move)
            detour = place in avoid if node == START else move.target[0] == "on" and move.target[1] in avoid
            if detour or (place is not None and place in passed):
                continue
            order += 1
            total = cost + move.cost
            heapq.heappush(
                queue,
                (
                    round(total + left[move.target], 6), -len(moves), order, move.target, (*moves, move), total,
                    passed | {place} if place is not None else passed,
                ),
            )  # fmt: skip
    return found


def _place(move: Move) -> Optional[object]:
    """The host a move gets to, or starts from. None if it stays where it is."""
    if move.source == START:
        return move.target[1] if move.target[0] == "at" else None
    return move.to_host


def tree(explored: Explored) -> dict[Node, Optional[Move]]:
    """The best move into every position that can be reached."""
    into: dict[Node, Optional[Move]] = {}
    queue: list[tuple[float, int, Node, Optional[Move]]] = [(0.0, 0, START, None)]
    order = 0
    while queue:
        cost, _, node, by = heapq.heappop(queue)
        if node in into:
            continue
        into[node] = by
        for move in explored.moves.get(node, ()):
            if move.target not in into:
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
            if move.target not in seen and not avoid(move):
                seen.add(move.target)
                queue.append(move.target)
    return seen
