"""The parts of a network that some routing table treats differently.

Reaching a network means reaching all of it. When a table on the way sends part
of its range elsewhere, that part has a route of its own or none at all, and has
to be looked at by itself.
"""
from typing import Optional

from app.routing.explore import Explorer, Move
from app.routing.facts import Area, Range

#: Parts named in one sentence.
_NAMED = 3


class Regions:
    def __init__(self, explorer: Explorer, whole: Area) -> None:
        self.explorer, self.whole = explorer, whole
        parts = {area.range: area for area in explorer.facts.parts_of[whole.network]}
        # Widest first at each address, so that what holds a part comes before it.
        order = sorted([whole.range, *parts], key=lambda r: (r.low, r.length))
        filled: dict[Range, int] = dict.fromkeys(order, 0)
        above: list[Range] = []
        for range_ in order:
            while above and not above[-1].holds(range_):
                above.pop()
            if above:
                filled[above[-1]] += _size(range_)
            above.append(range_)
        #: Each stands for its range without the parts inside it. Those that are
        #: nothing but their parts are left out.
        self.areas = [parts.get(r, whole) for r in order if filled[r] < _size(r)]

    def covered_by(self, path: list[Move]) -> list[Area]:
        """The parts this very route leads to: at each host, its line of the table is the one used."""
        steps = []
        for move in reversed(path):
            if move.host is not None and (move.entry is not None or move.kind == "attached"):
                steps.append(move)
            if move.source[0] in ("at", "facing", "port"):
                # What came before got to that host, and does not depend on where things go from there.
                break
        return [area for area in self.areas if all(self._sends(move, area) for move in steps)]

    def _sends(self, move: Move, area: Area) -> bool:
        assert move.host is not None
        choice = self.explorer.choose(move.host, area.range)
        if move.kind == "beyond":
            return not choice.covering
        return any(
            row.entry is move.entry if move.entry is not None else row.entry is None and row.network == move.network
            for row in choice.chosen
        )

    def missing_from(self, path: list[Move]) -> Optional[str]:
        """What a route does not lead to, as a sentence. None when it leads to all of it."""
        covered = {id(area) for area in self.covered_by(path)}
        lacking = self.describe([area for area in self.areas if id(area) not in covered])
        return f"Does not lead to {lacking}." if lacking else None

    def describe(self, areas: list[Area]) -> Optional[str]:
        """Some of the parts in words. None when there are none."""
        if not areas:
            return None
        inside = [area for area in areas if area is not self.whole]
        ranges = [a.range.text for a in inside if not any(b is not a and b.range.holds(a.range) for b in inside)]
        if len(inside) < len(areas):
            # The rest of it has no range of its own to name, so say what it is not.
            chosen = {id(area) for area in areas}
            others = [a.range.text for a in self.areas if a is not self.whole and id(a) not in chosen]
            return f"what lies outside {_listed(others)}" if others else "any part of it"
        return _listed(ranges)


def _size(range_: Range) -> int:
    return range_.high - range_.low + 1


def _listed(ranges: list[str]) -> str:
    more = f" and {len(ranges) - _NAMED} more" if len(ranges) > _NAMED else ""
    return ", ".join(ranges[:_NAMED]) + more
