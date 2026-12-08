"""Exact nodal solve and meter-loading predictions for a fixed topology."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from fractions import Fraction

from .model import CircuitError, Resistance


ZERO = Fraction(0)
ONE = Fraction(1)


@dataclass(frozen=True)
class Edge:
    id: str
    a: str
    b: str
    value: Resistance


@dataclass(frozen=True)
class Network:
    rails: dict[str, Fraction]
    free: tuple[str, ...]
    edges: tuple[Edge, ...]
    probes: tuple[tuple[str, str] | None, ...]

    def read(self, resistances, meter):
        """Return meter-terminal voltages, with None for unreferenced probes."""
        position = {name: i for i, name in enumerate(self.free)}
        support = {**self.rails}
        voltage, inverse = self._solve(resistances, position)
        support.update(zip(self.free, voltage))
        values = []
        for probe in self.probes:
            if probe is None:
                values.append(None)
                continue
            red, black = probe
            if red == black:
                values.append(ZERO)
                continue
            value = support[red] - support[black]
            if meter.input_ohms is not None and value:
                active = [(position[node], sign) for node, sign in ((red, 1), (black, -1)) if node in position]
                thevenin = sum(
                    (inversed_sign * sign * inverse[row][col]
                     for row, sign in active for col, inversed_sign in active), ZERO,
                )
                value *= meter.input_ohms / (meter.input_ohms + thevenin)
            values.append(value)
        return tuple(values)

    def _solve(self, resistances, position):
        n = len(position)
        if n == 0:
            return (), ()
        rows = [[ZERO] * (2 * n + 1) for _ in range(n)]
        for edge, resistance in zip(self.edges, resistances, strict=True):
            conductance = ONE / resistance
            for a, b in ((edge.a, edge.b), (edge.b, edge.a)):
                if a not in position:
                    continue
                row = rows[position[a]]
                row[position[a]] += conductance
                if b in position:
                    row[position[b]] -= conductance
                else:
                    row[n] += conductance * self.rails[b]
        for i, row in enumerate(rows):
            row[n + 1 + i] = ONE
        reduce_rows(rows, n)
        return tuple(row[n] for row in rows), tuple(tuple(row[n + 1:]) for row in rows)


def reduce_rows(rows, size):
    """Gauss-Jordan reduction of a positive-definite nodal matrix."""
    for index in range(size):
        pivot = rows[index][index]
        if not pivot:
            raise ArithmeticError("the anchored nodal matrix is singular")
        if pivot != ONE:
            rows[index] = [value / pivot for value in rows[index]]
        normalized = rows[index]
        for other, row in enumerate(rows):
            if other == index:
                continue
            factor = row[index]
            if factor:
                rows[other] = [value - factor * current for value, current in zip(row, normalized)]


def build_network(circuit, hypothesis):
    nodes = set(circuit.rails)
    parts = []
    for resistor in circuit.resistors:
        nodes.update((resistor.a, resistor.b))
        value = hypothesis.changes.get(resistor.id, resistor.value)
        parts.append(Edge(resistor.id, resistor.a, resistor.b, value))

    parent = {node: node for node in nodes}

    def root(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for edge in parts:
        if edge.value.kind == "short":
            a, b = sorted((root(edge.a), root(edge.b)))
            parent[b] = a

    rails = {}
    for name, voltage in circuit.rails.items():
        node = root(name)
        if node in rails and rails[node] != voltage:
            raise CircuitError(f"{hypothesis.id} shorts ideal rails at different voltages")
        rails[node] = voltage

    graph = defaultdict(set)
    edges = []
    for edge in parts:
        a, b = root(edge.a), root(edge.b)
        if edge.value.kind == "resistive" and a != b:
            graph[a].add(b)
            graph[b].add(a)
            edges.append(Edge(edge.id, a, b, edge.value))
    reachable = set(rails)
    to_visit = deque(rails)
    while to_visit:
        node = to_visit.popleft()
        for adjacent in graph[node] - reachable:
            reachable.add(adjacent)
            to_visit.append(adjacent)

    probes = []
    for probe in circuit.probes:
        red, black = root(probe.red), root(probe.black)
        probes.append((red, black) if red == black or (red in reachable and black in reachable) else None)
    free = tuple(sorted(reachable - rails.keys()))
    active = tuple(edge for edge in edges if edge.a in reachable and (edge.a not in rails or edge.b not in rails))
    return Network(rails, free, active, tuple(probes))
