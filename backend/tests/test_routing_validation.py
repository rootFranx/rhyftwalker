"""Compares the route engine with an independent packet simulator, on fixed networks.

The short version, for every test run. `python -m routing_validation` is the
extended one. See docs/routing-validation.md.
"""
import ast
import hashlib
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from random import Random
from typing import Any

import pytest

from app.routing import engine, explore, regions, search
from app.schemas.route import ReachItem
from routing_validation import __main__ as command
from routing_validation import compare, scenarios
from routing_validation.compare import Result, check, diagnose, shrink
from routing_validation.engine import AskedEngine
from routing_validation.generator import generate
from routing_validation.records import Entry, Interface, Records, Tunnel

FOLDER = Path(compare.__file__).parent
#: The seeds of the short comparison, and how many networks of each.
SEEDS, NETWORKS = (1, 2, 3, 4), 40


# --- independent of what it checks ------------------------------------------------


def test_only_the_adapter_knows_the_application() -> None:
    knowing = set()
    for file in FOLDER.glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            names += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not (isinstance(node, ast.ImportFrom) and node.level), f"{file.name}: relative import"
            for name in names:
                top = name.split(".")[0]
                assert top in {"app", "routing_validation"} or top in sys.stdlib_module_names, f"{file.name}: {name}"
                if top == "app" or name == "routing_validation.engine":
                    knowing.add(file.name)
    assert knowing == {"engine.py", "__main__.py"}


def test_the_simulator_runs_without_the_application() -> None:
    code = (
        "import sys; sys.modules['app'] = None\n"  # Importing it would now fail.
        "from routing_validation.compare import generate\n"
        "from routing_validation.scenarios import SCENARIOS\n"
        "assert all(case.simulated() == case.answer for case in SCENARIOS)\n"
        "assert not [name for name in sys.modules if name.startswith('app.')]\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=FOLDER.parent, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_the_application_does_not_use_the_simulator() -> None:
    for file in (FOLDER.parent / "app").rglob("*.py"):
        assert "routing_validation" not in file.read_text(encoding="utf-8"), file


# --- right on networks worked out by hand -----------------------------------------


@pytest.mark.parametrize("case", scenarios.SCENARIOS, ids=lambda case: case.name)
def test_both_are_right_about_a_network_worked_out_by_hand(case: scenarios.Scenario) -> None:
    [found] = AskedEngine(case.records).trace(case.source, case.destination, **case.options)
    assert (case.simulated(), found.outcome) == (case.answer, case.answer)


# --- the same on random networks --------------------------------------------------


@pytest.mark.parametrize("seed", SEEDS)
def test_the_engine_agrees_with_the_simulator(seed: int) -> None:
    total = Result()
    for number in range(NETWORKS):
        total.add(check(seed, number, AskedEngine))
        if total.new:
            _, _, first = total.new[0]
            pytest.fail(
                f"{len(total.new)} differences on network {number} of seed {seed}. To see them all:\n"
                f"  python -m routing_validation --seed {seed} --only {number} --details 99\n\n"
                + diagnose(generate(seed, number)[0], first, AskedEngine),
                pytrace=False,
            )
    # Enough was asked, and with every kind of answer, for agreement to mean something.
    assert total.questions > 1000 and total.routes > 200
    assert set(total.outcomes) == {"reachable", "partial", "uncertain", "port_only", "unreachable"}


def test_a_seed_always_gives_the_same_networks() -> None:
    texts = "".join(generate(1, number)[0].to_json() for number in range(20))
    # Changing the generator changes this. Then say so, since the seeds in old reports mean something else.
    assert hashlib.sha256(texts.encode()).hexdigest()[:16] == "fb81ea6996fca087"
    assert generate(1, 0)[0] != generate(2, 0)[0]


def test_whether_a_place_is_certain_is_compared() -> None:
    assert "certain" in ReachItem.model_fields


# --- the differences that were left as they are ------------------------------------

KNOWN = {
    compare.NO_NETWORK: Records(
        {"me": "me", "exit": "exit", "far": "far"}, {"deep": "10.9.0.0/24"},
        [Interface("i", "exit", "deep", "10.9.0.1"), Interface("j", "far", "deep", "10.9.0.5"), Interface("k", "far", None, "10.9.0.5")],
        [Tunnel("t", "me", "exit", "port_forward", port=8443, protocol="tcp", leads_to="10.9.0.5:443")],
    ),
}  # fmt: skip


@pytest.mark.parametrize("kind", compare.KNOWN)
def test_a_known_difference_is_still_there(kind: str) -> None:
    """If this fails, the engine was corrected. Then take it out here and in `compare.KNOWN`."""
    found = set()
    for attempt in range(20):  # Which address is asked for is left to chance.
        comparison = compare.Comparison(KNOWN[kind], Random(attempt), AskedEngine)
        comparison.from_host("me")
        found |= {difference.kind for difference in comparison.found}
    assert found == {kind}


#: Accepted as a difference until the engine was corrected: two equal entries for a part of a network.
EQUAL_ENTRIES = Records(
    {"me": "me"}, {"far": "10.1.0.0/24", "near": "10.3.0.0/24"}, [Interface("i", "me", "near", "10.3.0.5", "eth0")], [],
    [Entry("a", "me", "10.1.0.0/25", gateway="10.3.0.1", network="far"), Entry("b", "me", "10.1.0.0/25", gateway="10.3.0.9")],
)  # fmt: skip


def _equal_entries() -> list[compare.Difference]:
    comparison = compare.Comparison(EQUAL_ENTRIES, Random(1), AskedEngine)
    comparison.from_host("me")
    return comparison.found


def test_equal_entries_for_a_part_are_no_longer_a_difference(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _equal_entries() == []
    # The random networks that showed it.
    assert check(1, 1443, AskedEngine).differences == check(3, 297, AskedEngine).differences == []
    # Should it come back, it is a new difference like any other, and fails a run.
    _equal_entries_for_a_part_unsaid(monkeypatch)
    kinds = {found.kind for found in _equal_entries()}
    assert kinds == {"route to network by itself"} and not kinds & set(compare.KNOWN)


# --- finds the faults the old engine had ---------------------------------------------

WRONG_BEFORE = [case for case in scenarios.SCENARIOS if case.before != case.answer]


@pytest.mark.parametrize("case", WRONG_BEFORE, ids=lambda case: case.name)
def test_the_answers_of_the_old_engine_are_noticed(case: scenarios.Scenario) -> None:
    """`before` is what the first version of the engine really answered."""
    assert case.simulated() != case.before


def test_every_finding_about_routes_is_among_them() -> None:
    # The fifth was about a page of the interface, and not the engine.
    assert {case.finding for case in WRONG_BEFORE} == {1, 2, 3, 4, 6, 7, 8, None}


def _no_protocols(patch: pytest.MonkeyPatch) -> None:
    patch.setattr(explore.Explorer, "_mismatch", lambda self, via, tunnel: None)


def _any_listener_in_a_chain(patch: pytest.MonkeyPatch) -> None:
    accepts = explore.Explorer._accepts
    patch.setattr(
        explore.Explorer, "_accepts", lambda self, t, address, inside: (None, None) if inside else accepts(self, t, address, inside)
    )


def _any_address_of_a_listener(patch: pytest.MonkeyPatch) -> None:
    accepts = explore.Explorer._accepts

    def faulty(self: Any, tunnel: Any, address: Any, inside: bool) -> Any:
        local = (tunnel.listener_address or "").startswith(("127.", "localhost"))
        return accepts(self, tunnel, address, inside) if inside or local or not tunnel.listener_address else (None, None)

    patch.setattr(explore.Explorer, "_accepts", faulty)


def _networks_only_as_a_whole(patch: pytest.MonkeyPatch) -> None:
    init = regions.Regions.__init__

    def faulty(self: Any, explorer: Any, whole: Any) -> None:
        init(self, explorer, whole)
        self.areas = [whole]

    patch.setattr(regions.Regions, "__init__", faulty)


def _each_host_only_once(patch: pytest.MonkeyPatch) -> None:
    pointless = search._pointless

    def faulty(move: Any, passed: Any) -> bool:
        again = move.to_host is not None and any(p[1:2] == (move.to_host,) for p in passed if p[0] in ("at", "through"))
        return again or pointless(move, passed)

    patch.setattr(search, "_pointless", faulty)


def _own_addresses_never_old(patch: pytest.MonkeyPatch) -> None:
    patch.setattr(explore.Explorer, "lands", lambda self, node, target, item: explore.Move(node, target, None, network=item.network))


def _doubt_costs_little(patch: pytest.MonkeyPatch) -> None:
    """Doubt still shows in what a route costs, but no longer outweighs a step."""
    step = 100
    for name, cost in {"STEP": step, "_TUNNEL": step, "_PROXIED": 0, "_AGEING": 0, "_ASSUMED": 0}.items():
        patch.setattr(explore, name, cost)
    for name in ("_STALE_RECORD", "_STALE_TUNNEL", "_INFERRED"):
        patch.setattr(explore, name, 1)
    patch.setattr(explore, "_NOT_UP", {state: int(cost > 0) for state, cost in explore._NOT_UP.items()})
    patch.setattr(engine, "STEP", step)
    patch.setattr(engine, "DOUBTFUL", 1)
    patch.setattr(engine, "_doubtful", lambda path: sum(move.cost for move in path) % step != 0)


def _equal_entries_for_a_part_unsaid(patch: pytest.MonkeyPatch) -> None:
    routed = explore.Explorer._routed

    def faulty(self: Any, *asked: Any) -> Any:
        for move in routed(self, *asked):
            if move.part and any("equal ways" in doubt for doubt in move.doubts):
                move = replace(move, doubts=move.doubts[1:], cost=move.cost - explore._INFERRED)
            yield move

    patch.setattr(explore.Explorer, "_routed", faulty)


def _routes_carry_anything(patch: pytest.MonkeyPatch) -> None:
    follow = explore.Explorer._follow

    def faulty(self: Any, node: Any, host: str, row: Any, area: Any, tag: Any) -> Any:
        if row.entry is not None and row.entry.protocol is not None:
            row = replace(row, entry=replace(row.entry, protocol=None))
        yield from follow(self, node, host, row, area, tag)

    patch.setattr(explore.Explorer, "_follow", faulty)


#: What the old engine did, put back into the present one, and a network of the
#: first seed that comes shortly before the first to show it, to save time.
FAULTS: dict[str, tuple[Callable[[pytest.MonkeyPatch], None], int]] = {
    "1: protocols are not followed": (_no_protocols, 0),
    "2: a chain goes into any listener": (_any_listener_in_a_chain, 200),
    "3: listeners are open on every address": (_any_address_of_a_listener, 0),
    "4: a network is all or nothing": (_networks_only_as_a_whole, 0),
    "7: a host is passed only once": (_each_host_only_once, 150),
    "8: doubt does not come last": (_doubt_costs_little, 0),
    "an old address of a pivot counts as current": (_own_addresses_never_old, 450),
    "equal entries for a part are not said": (_equal_entries_for_a_part_unsaid, 1440),
    "a route carries what it does not let through": (_routes_carry_anything, 0),
}


@pytest.mark.parametrize("fault", FAULTS)
def test_random_networks_find_an_old_fault_put_back(fault: str, monkeypatch: pytest.MonkeyPatch) -> None:
    put_back, first = FAULTS[fault]
    put_back(monkeypatch)
    assert any(check(1, number, AskedEngine).new for number in range(first, first + 300)), "300 networks did not show it"


# --- and says enough to look into it ----------------------------------------------------


def _first_difference() -> tuple[int, Records, compare.Difference]:
    """Of a kind that has a route to show."""
    for number in range(100):
        for _, _, difference in check(1, number, AskedEngine).new:
            if difference.kind == "trace host":
                return number, generate(1, number)[0], difference
    raise AssertionError("no difference")


def test_a_difference_is_explained_on_a_small_network(monkeypatch: pytest.MonkeyPatch) -> None:
    _any_address_of_a_listener(monkeypatch)
    _, records, difference = _first_difference()
    small = shrink(records, difference, AskedEngine)
    size = Counter({n: len(getattr(records, n)) - len(getattr(small, n)) for n in ("hosts", "interfaces", "tunnels", "entries")})
    assert min(size.values()) >= 0 and size.total() > 0
    assert Records.from_json(small.to_json()) == small
    text = diagnose(records, difference, AskedEngine)
    assert text.startswith(str(difference)) and small.to_json() in text
    for part in ("engine:", "simulator:", "route 1", "What the simulator did with what is certain only:", "can open tcp connections"):
        assert part in text


def test_the_command_fails_when_there_is_a_difference(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    asked = ["--networks", "3", "--jobs", "1"]
    assert command.main(asked) == 0
    assert "new differences: 0" in capsys.readouterr().out
    with monkeypatch.context() as patch:
        _any_address_of_a_listener(patch)
        number, _, _ = _first_difference()
        assert command.main(["--only", str(number), "--details", "1"]) == 1
        shown = capsys.readouterr().out
    assert f"--seed 1 --only {number}" in shown and "The smallest network found" in shown
