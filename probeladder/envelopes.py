"""Calculate certified per-probe envelopes on shared tolerance cells."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from itertools import product

from .model import CircuitError
from .physics import build_network


@dataclass(frozen=True)
class Cell:
    hypothesis: int
    counts: tuple[tuple[int, int] | None, ...]
    voltages: tuple[tuple[Fraction, Fraction] | None, ...]


@dataclass(frozen=True)
class Analysis:
    cells: tuple[Cell, ...]
    corner_solves: int
    refined_parts: dict[str, tuple[str, ...]]


def _choices(network, refine):
    bounds = tuple(edge.value.bounds() for edge in network.edges)
    uncertain = sorted(
        (i for i, (lower, upper) in enumerate(bounds) if lower != upper),
        key=lambda i: (-network.edges[i].value.tolerance, network.edges[i].id),
    )
    splits = set(uncertain[:refine])
    axes = []
    for i, (lower, upper) in enumerate(bounds):
        if i in splits:
            middle = (lower + upper) / 2
            axes.append(((lower, middle), (middle, upper)))
        else:
            axes.append(((lower, upper),))
    estimate = 3 ** len(splits) * 2 ** (len(uncertain) - len(splits))
    return axes, tuple(network.edges[i].id for i in sorted(splits)), estimate


def _one_cell(network, box, meter, solved, hypothesis):
    minima = [None] * len(network.probes)
    maxima = minima.copy()
    for corner in product(*(tuple(dict.fromkeys(axis)) for axis in box)):
        if corner not in solved:
            solved[corner] = network.read(corner, meter)
        for probe, value in enumerate(solved[corner]):
            if value is None:
                continue
            if minima[probe] is None or value < minima[probe]:
                minima[probe] = value
            if maxima[probe] is None or value > maxima[probe]:
                maxima[probe] = value
    intervals = tuple((lo, hi) if lo is not None else None for lo, hi in zip(minima, maxima))
    return Cell(
        hypothesis,
        tuple(None if span is None else meter.possible_counts(*span) for span in intervals),
        intervals,
    )


def analyze(circuit, *, refine=0, max_corners=12_000):
    if type(refine) is not int or refine not in range(5):
        raise CircuitError("refinement must be between 0 and 4")
    if type(max_corners) is not int or max_corners < 1:
        raise CircuitError("corner limit must be positive")

    configurations = []
    total = 0
    refined_parts = {}
    for hypothesis in circuit.hypotheses:
        network = build_network(circuit, hypothesis)
        axes, refined, required = _choices(network, refine)
        configurations.append((network, axes, required))
        refined_parts[hypothesis.id] = refined
        total += required
    if total > max_corners:
        raise CircuitError(f"this analysis needs {total:,} exact corner solves, above the {max_corners:,} limit")

    cells = []
    solved_count = 0
    for hypothesis, (network, axes, expected) in enumerate(configurations):
        solved = {}
        for box in product(*axes):
            cells.append(_one_cell(network, box, circuit.meter, solved, hypothesis))
        if len(solved) != expected:
            raise ArithmeticError("unexpected number of distinct tolerance corners")
        solved_count += len(solved)
    return Analysis(tuple(cells), solved_count, refined_parts)
