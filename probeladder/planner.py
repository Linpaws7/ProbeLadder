"""Minimax measurement planning over sets of possible faults and tolerance cells."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import cache
from itertools import combinations

from .model import CircuitError


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


@dataclass(frozen=True)
class Branch:
    lower: int | None
    upper: int | None
    survivors: int


class Planner:
    def __init__(self, circuit, analysis, max_states=40_000):
        if type(max_states) is not int or max_states < 1:
            raise CircuitError("search state limit must be positive")
        self.circuit = circuit
        self.analysis = analysis
        self.cells = analysis.cells
        self.initial = (1 << len(self.cells)) - 1
        self.probes = (1 << len(circuit.probes)) - 1
        self.max_states = max_states
        self.visited = 0
        self.partition = cache(self._partition)
        self.best = cache(self._solve)
        self._fault_bits = cache(self._hypotheses)

    def _tick(self):
        if self.visited == self.max_states:
            raise CircuitError(f"search exceeded {self.max_states:,} states. Try a lower depth or less refinement")
        self.visited += 1

    def _hypotheses(self, state):
        result = 0
        for index in bits(state):
            result |= 1 << self.cells[index].hypothesis
        return result

    def names(self, state):
        return [self.circuit.hypotheses[index].id for index in bits(self._fault_bits(state))]

    def ambiguity(self, state):
        return self._fault_bits(state).bit_count()

    def restrict(self, state, probe, count):
        survivors = 0
        for index in bits(state):
            limits = self.cells[index].counts[probe]
            if limits is None or limits[0] <= count <= limits[1]:
                survivors |= 1 << index
        return survivors

    def _partition(self, state, probe):
        # Inclusive integer intervals add a cell at lo and remove it at hi + 1.
        events = defaultdict(int)
        possible = 0
        for index in bits(state):
            bit = 1 << index
            limits = self.cells[index].counts[probe]
            if limits is None:
                possible |= bit
            else:
                lo, hi = limits
                events[lo] ^= bit
                events[hi + 1] ^= bit

        points = sorted(events)
        result = []
        if possible:
            result.append(Branch(None, points[0] - 1 if points else None, possible))
        for i, lower in enumerate(points):
            possible ^= events[lower]
            upper = points[i + 1] - 1 if i + 1 < len(points) else None
            if possible:
                result.append(Branch(lower, upper, possible))
        return tuple(result)

    def children(self, state, probe):
        return tuple(dict.fromkeys(branch.survivors for branch in self.partition(state, probe)))

    def _solve(self, state, available, depth):
        """Minimize the worst number of remaining hypotheses with at most depth probes."""
        self._tick()
        best_score = self.ambiguity(state)
        best_probe = None
        if best_score <= 1 or depth == 0:
            return best_score, best_probe
        for probe in bits(available):
            outcomes = self.children(state, probe)
            if outcomes == (state,):
                continue
            remaining = available ^ (1 << probe)
            worst = 0
            for child in outcomes:
                lowest, _ = self.best(child, remaining, depth - 1)
                worst = max(worst, lowest)
                if worst >= best_score:
                    break
            if worst < best_score:
                best_score, best_probe = worst, probe
                if best_score == 1:
                    break
        return best_score, best_probe

    def fixed_curve(self, state, available, depth):
        """Independent exhaustive baseline over nonadaptive probe subsets."""
        usable = tuple(bits(available))
        if len(usable) > 10:
            raise CircuitError("fixed comparison supports at most 10 remaining probes")
        best = self.ambiguity(state)
        frontier = [{"depth": 0, "worst_hypotheses": best, "probes": []}]
        for limit in range(1, depth + 1):
            winner = None
            for chosen in combinations(usable, limit):
                self._tick()
                observations = {state}
                for probe in chosen:
                    observations = {child for mask in observations for child in self.children(mask, probe)}
                    if len(observations) > self.max_states:
                        raise CircuitError("fixed comparison exceeded the live-state limit")
                score = max(map(self.ambiguity, observations))
                if score < best:
                    best, winner = score, chosen
                    if best == 1:
                        break
            if winner is not None:
                frontier.append({"depth": limit, "worst_hypotheses": best,
                                 "probes": [self.circuit.probes[index].id for index in winner]})
            if best <= 1:
                break
        return frontier

    def plan(self, state, available, depth, *, compare_fixed=False):
        if type(depth) is not int or not 0 <= depth <= 16:
            raise CircuitError("depth must be an integer between 0 and 16")
        if not state:
            raise CircuitError("there is no hypothesis left to plan")
        depth = min(depth, available.bit_count())
        count = self.ambiguity(state)
        frontier = [{"depth": 0, "worst_hypotheses": count, "first_probe": None}]
        recommendation = None
        for limit in range(1, depth + 1):
            worst, probe = self.best(state, available, limit)
            if worst < frontier[-1]["worst_hypotheses"]:
                recommendation = probe
                frontier.append({
                    "depth": limit, "worst_hypotheses": worst,
                    "first_probe": self.circuit.probes[probe].id,
                })
            if worst <= 1:
                break
        result = {
            "remaining": self.names(state),
            "requested_depth": depth,
            "frontier": frontier,
            "next": None,
        }
        if recommendation is not None:
            probe = self.circuit.probes[recommendation]
            meter = self.circuit.meter
            future = available ^ (1 << recommendation)
            probes_left = frontier[-1]["depth"] - 1
            branches = []
            for branch in self.partition(state, recommendation):
                _, following = self.best(branch.survivors, future, probes_left)
                branches.append({
                    "min_count": branch.lower, "max_count": branch.upper,
                    "min_v": None if branch.lower is None else meter.volts(branch.lower),
                    "max_v": None if branch.upper is None else meter.volts(branch.upper),
                    "remaining": self.names(branch.survivors),
                    "then": None if following is None else self.circuit.probes[following].id,
                })
            result["next"] = {
                "id": probe.id, "red": probe.red, "black": probe.black,
                "branches": branches,
            }
        if compare_fixed:
            result["fixed_frontier"] = self.fixed_curve(state, available, depth)
        result["search_states"] = self.visited
        return result
