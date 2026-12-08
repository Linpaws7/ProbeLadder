"""Verify circuit envelopes and planning against independent small-case oracles."""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from fractions import Fraction as F
from functools import cache
from itertools import product

from probeladder.envelopes import Analysis, Cell, analyze
from probeladder.model import Circuit, Hypothesis, Meter, Probe, Resistance, Resistor
from probeladder.physics import build_network
from probeladder.planner import Planner


def explicit_loaded_read(rails, resistors, probe, input_ohms):
    """Insert a physical meter-resistance branch and solve without an inverse."""
    free = sorted({node for a, b, _ in resistors for node in (a, b)} - rails.keys())
    n = len(free)
    if input_ohms is not None:
        resistors = (*resistors, (probe.red, probe.black, input_ohms))
    rows = []
    for node in free:
        incidence = Counter()
        rhs = F(0)
        for a, b, ohms in resistors:
            if node == a:
                other = b
            elif node == b:
                other = a
            else:
                continue
            y = F(1) / ohms
            incidence[node] += y
            if other in rails:
                rhs += y * rails[other]
            else:
                incidence[other] -= y
        rows.append([F(incidence[key]) for key in free] + [rhs])

    # Forward elimination and back-substitution instead of the production inverse.
    for i in range(n):
        for j in range(i + 1, n):
            scale = rows[j][i] / rows[i][i]
            for k in range(i, n + 1):
                rows[j][k] -= scale * rows[i][k]
    unknown = {}
    for i in range(n - 1, -1, -1):
        subtraction = sum(rows[i][j] * unknown[free[j]] for j in range(i + 1, n))
        unknown[free[i]] = (rows[i][-1] - subtraction) / rows[i][i]
    all_nodes = {**rails, **unknown}
    return all_nodes[probe.red] - all_nodes[probe.black]


def random_circuit(rng):
    rails = {"v": F(rng.randint(1, 18)), "g": F(rng.randint(-5, 0))}
    nodes = ["a", "b", "c"]
    wiring = [("v", "a"), ("g", "a"), ("a", "b"), ("b", "c"), ("c", rng.choice(tuple(rails)))]
    if rng.getrandbits(1):
        wiring.append(("a", "c"))
    resistors = tuple(Resistor(
        str(i), a, b,
        Resistance(F(rng.randint(1, 800) * rng.choice((1, 100, 1000))), F(rng.randint(0, 4), 20)),
    ) for i, (a, b) in enumerate(wiring))
    probes = (Probe("ag", "a", "g"), Probe("cb", "c", "b"), Probe("vg", "v", "g"))
    meter = Meter(F(rng.randint(10, 100_000)) if rng.getrandbits(1) else None, F(1, 1000), F(1, 200), 2)
    return Circuit("Generated case", rails, resistors, probes, (Hypothesis("h", "Test", {}),), meter)


def check_electronics(count, rng):
    comparisons = 0
    corner_checks = 0
    for case in range(count):
        circuit = random_circuit(rng)
        hypothesis = circuit.hypotheses[0]
        network = build_network(circuit, hypothesis)
        analysis = analyze(circuit)
        bounds = tuple(edge.value.bounds() for edge in network.edges)
        intervals = analysis.cells[0].voltages
        sampled = [
            tuple(lo + F(rng.randint(1, 254), 255) * (hi - lo) for lo, hi in bounds)
            for _ in range(5)
        ]
        if case < 18:
            corners = list(product(*(tuple(dict.fromkeys(item)) for item in bounds)))
            sampled += corners
            corner_checks += len(corners)
        for readings_at in sampled:
            expected = network.read(readings_at, circuit.meter)
            edges = tuple((edge.a, edge.b, ohms) for edge, ohms in zip(network.edges, readings_at))
            for probe, (lo, hi), value in zip(circuit.probes, intervals, expected):
                explicit = explicit_loaded_read(network.rails, edges, probe, circuit.meter.input_ohms)
                if value != explicit or not lo <= explicit <= hi:
                    raise AssertionError(f"electrical oracle mismatch in case {case}, {probe.id}")
                comparisons += 1
    return {"circuits": count, "direct_loaded_solves_checked": comparisons, "explicit_corner_samples": corner_checks}


def naive_plan(cells, readers):
    """Enumerate individual display values rather than sweeping intervals."""
    @cache
    def count(state):
        return len({cells[i].hypothesis for i in state})

    @cache
    def solve(state, probes, depth):
        if not depth or count(state) <= 1:
            return count(state)
        best = count(state)
        for probe in probes:
            seen = set()
            for reading in readers:
                compatible = tuple(
                    i for i in state
                    if cells[i].counts[probe] is None or cells[i].counts[probe][0] <= reading <= cells[i].counts[probe][1]
                )
                if compatible:
                    seen.add(compatible)
            remaining = tuple(i for i in probes if i != probe)
            best = min(best, max(solve(child, remaining, depth - 1) for child in seen))
        return best

    return solve


def check_planner(count, rng):
    checked = 0
    outcomes = Counter()
    for _ in range(count):
        size, n_probes = rng.randint(2, 6), rng.randint(1, 5)
        cells = []
        for i in range(size):
            intervals = []
            for _ in range(n_probes):
                begin = rng.randint(-3, 2)
                end = rng.randint(begin, 4)
                intervals.append(None if rng.randrange(12) == 0 else (begin, end))
            cells.append(Cell(i // 2 if i > 2 else i, tuple(intervals), (None,) * n_probes))
        n_hypotheses = max(cell.hypothesis for cell in cells) + 1
        circuit = Circuit(
            "Synthetic readings", {}, (), tuple(Probe(str(p), "a", "g") for p in range(n_probes)),
            tuple(Hypothesis(str(i), "Test", {}) for i in range(n_hypotheses)),
            Meter(None, F(1), F(0), 0),
        )
        planner = Planner(circuit, Analysis(tuple(cells), 0, {}))
        oracle = naive_plan(cells, range(-4, 6))
        for budget in range(n_probes + 1):
            optimal = oracle(tuple(range(size)), tuple(range(n_probes)), budget)
            actual, _ = planner.best(planner.initial, planner.probes, budget)
            if optimal != actual:
                raise AssertionError("interval-sweep planner disagreed with enumerated readings")
            checked += 1
        outcomes[str(actual)] += 1
    return {"cases": count, "probe_budgets_matched": checked, "final_ambiguity_histogram": dict(sorted(outcomes.items()))}


def run(electrical_cases, planning_cases, seed):
    rng = random.Random(seed)
    return {"seed": seed, "electrical": check_electronics(electrical_cases, rng),
            "planner": check_planner(planning_cases, rng)}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--electrical", type=int, default=320)
    cli.add_argument("--planning", type=int, default=400)
    cli.add_argument("--seed", type=int, default=7219)
    args = cli.parse_args()
    if args.electrical < 1 or args.planning < 1:
        cli.error("case counts must be positive")
    print(json.dumps(run(args.electrical, args.planning, args.seed), indent=2))


if __name__ == "__main__":
    main()
