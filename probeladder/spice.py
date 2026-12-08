"""Emit a nominal SPICE operating-point deck for one loaded probe."""

from decimal import Decimal, localcontext

from .model import CircuitError
from .physics import build_network


def _scalar(value):
    with localcontext() as context:
        context.prec = 60
        return str(Decimal(value.numerator) / Decimal(value.denominator))


def nominal_deck(circuit, hypothesis, probe_index):
    network = build_network(circuit, hypothesis)
    selected = network.probes[probe_index]
    if selected is None:
        raise CircuitError("this probe has an unreferenced lead in the selected hypothesis")

    nodes = {key: "0" for key, value in network.rails.items() if value == 0}
    red, black = selected
    # Same-node probes can be zero even on an unanchored, collapsed island.
    if red == black and red not in network.rails and red not in network.free:
        nodes[red] = "0"
    labels = sorted(set(network.rails) | set(network.free))
    for i, key in enumerate(labels, 1):
        nodes.setdefault(key, f"n{i}")

    lines = [f"ProbeLadder {hypothesis.id} {circuit.probes[probe_index].id}",
             "* Nominal values. Read v(probe_v) after the operating point."]
    for name, target in sorted(nodes.items()):
        lines.append(f"* {target} = {name}")
    for index, (key, value) in enumerate(sorted(network.rails.items()), 1):
        if value:
            lines.append(f"Vrail{index} {nodes[key]} 0 DC {_scalar(value)}")
    for index, edge in enumerate(network.edges, 1):
        lines.append(f"R{index} {nodes[edge.a]} {nodes[edge.b]} {_scalar(edge.value.ohms)}")
    if circuit.meter.input_ohms is not None and nodes[red] != nodes[black]:
        lines.append(f"Rmeter {nodes[red]} {nodes[black]} {_scalar(circuit.meter.input_ohms)}")
    lines.extend((f"Eprobe probe_v 0 {nodes[red]} {nodes[black]} 1", ".op", ".end"))
    return "\n".join(lines) + "\n"
