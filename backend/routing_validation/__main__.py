"""The extended run: many random networks, on several processors at once."""
import argparse
import multiprocessing
import os
import sys
import time
from collections import Counter
from collections.abc import Iterable
from typing import Optional

from routing_validation.compare import KNOWN, Result, check, diagnose
from routing_validation.engine import AskedEngine
from routing_validation.generator import generate
from routing_validation.scenarios import OLD_ENGINE, SCENARIOS


def _check(work: tuple[int, int]) -> Result:
    return check(*work, AskedEngine)


def _add_all(total: Result, results: Iterable[Result]) -> None:
    for result in results:
        total.add(result)


def scenarios() -> tuple[int, int]:
    """How many of the hand-made networks the simulator and the engine get wrong."""
    wrong = {"simulator": 0, "engine": 0}
    for case in SCENARIOS:
        [found] = AskedEngine(case.records).trace(case.source, case.destination, **case.options)
        for who, answer in (("simulator", case.simulated()), ("engine", found.outcome)):
            if answer != case.answer:
                wrong[who] += 1
                was = f", as in {OLD_ENGINE}" if who == "engine" and answer == case.before else ""
                print(f"  {who} is wrong about {case.name!r}: {answer}{was}, should be {case.answer}")
    return wrong["simulator"], wrong["engine"]


def main(arguments: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m routing_validation", description=__doc__)
    parser.add_argument("--seed", type=int, default=1, help="another seed gives other networks (default 1)")
    parser.add_argument("--networks", type=int, default=2500, help="how many of them (default 2500)")
    parser.add_argument("--only", type=int, metavar="NUMBER", help="just this network of the seed, with all details")
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1), help="processes at once (default at most 4)")
    parser.add_argument("--details", type=int, default=3, help="differences to explain in full (default 3)")
    options = parser.parse_args(arguments)
    if options.networks < 1 or options.jobs < 1:
        parser.error("--networks and --jobs start at 1")

    print(f"{len(SCENARIOS)} hand-made networks")
    simulator_wrong, engine_wrong = scenarios()
    print(f"  simulator wrong {simulator_wrong}, engine wrong {engine_wrong}")

    numbers = [options.only] if options.only is not None else range(options.networks)
    started, total = time.monotonic(), Result()
    work = [(options.seed, number) for number in numbers]
    if options.jobs == 1 or len(work) == 1:
        _add_all(total, map(_check, work))
    else:
        with multiprocessing.Pool(options.jobs) as pool:
            _add_all(total, pool.imap(_check, work, chunksize=10))
    print(f"seed {options.seed}: {total.networks} random networks, {total.questions} questions, {total.routes} routes, {time.monotonic() - started:.0f} s")
    print("  engine's answers: " + ", ".join(f"{count} {outcome}" for outcome, count in total.outcomes.most_common()))
    print(f"  new differences: {len(total.new)}, known ones: {len(total.differences) - len(total.new)}")
    for kind, count in Counter(d.kind for _, _, d in total.differences).most_common():
        seed, number, _ = next(d for d in total.differences if d[2].kind == kind)
        print(f"    {count:5} {'known: ' if kind in KNOWN else ''}{kind}, first with --seed {seed} --only {number}")
    shown: dict[str, tuple[int, int]] = {}
    for seed, number, difference in total.new if options.only is None else total.differences:
        if difference.kind not in shown and len(shown) < options.details:
            shown[difference.kind] = (seed, number)
            print(f"\n--- seed {seed}, network {number}\n{diagnose(generate(seed, number)[0], difference, AskedEngine)}", flush=True)
    return 1 if total.new or simulator_wrong or engine_wrong else 0


if __name__ == "__main__":
    sys.exit(main())
