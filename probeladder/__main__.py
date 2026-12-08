"""Plan and practise voltage measurements on passive DC circuits."""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from dataclasses import replace
from fractions import Fraction
from importlib.resources import files

from . import __version__
from .envelopes import analyze
from .model import CircuitError, from_json, load, number
from .physics import build_network
from .planner import Planner, bits
from .spice import nominal_deck


LESSONS = ("adaptive", "bridge", "loading", "shared-tolerance", "ambiguous")


def clean(text):
    return " ".join("".join(char if char.isprintable() else " " for char in text).split())


def _lesson_json(name):
    return files("probeladder").joinpath("lessons").joinpath(name + ".json").read_text(encoding="utf-8")


def _circuit(source):
    return from_json(_lesson_json(source)) if source in LESSONS else load(source)


def _planner(circuit, args):
    return Planner(circuit, analyze(circuit, refine=args.refine, max_corners=args.corner_limit), args.state_limit)


def _depth(depth, *, practice=False):
    if not int(practice) <= depth <= 16:
        raise CircuitError(f"depth must be between {int(practice)} and 16")
    return depth


def _probe_id(circuit, name):
    for index, probe in enumerate(circuit.probes):
        if probe.id == name:
            return index
    raise CircuitError(f"unknown probe {name!r}. Available: {', '.join(probe.id for probe in circuit.probes)}")


def _observed(planner, raw):
    circuit = planner.circuit
    state, available = planner.initial, planner.probes
    entries = []
    first_mismatch = None
    for reading in raw:
        name, separator, value = reading.partition("=")
        if not separator:
            raise CircuitError("readings must have the form probe_id=voltage")
        probe = _probe_id(circuit, name)
        flag = 1 << probe
        if not available & flag:
            raise CircuitError(f"probe {name!r} was supplied more than once")
        count = circuit.meter.exact_count(number(value, name + " reading"))
        state = planner.restrict(state, probe, count)
        available ^= flag
        entries.append({"probe": name, "count": count, "volts": circuit.meter.volts(count)})
        if not state and first_mismatch is None:
            first_mismatch = name
    return state, available, entries, first_mismatch


def _interval(lower, upper):
    if lower is None and upper is None:
        return "any displayed voltage"
    if lower is None:
        return f"up to {upper} V"
    if upper is None:
        return f"{lower} V and above"
    if lower == upper:
        return f"{lower} V"
    return f"{lower} to {upper} V"


def _plan_text(report):
    print(clean(report["title"]))
    for row in report["observations"]:
        print(f"  Observed {row['probe']} at {row['volts']} V")
    if not report["remaining"]:
        print(f"Reading {report['contradiction_at']} first ruled out every declared hypothesis.")
        print("Check the meter settings, connections and the list of possible faults.")
        return

    print("Possible hypotheses: " + ", ".join(report["remaining"]))
    for row in report["frontier"][1:]:
        print(f"  Up to {row['depth']} adaptive reading(s) -> at most {row['worst_hypotheses']} remaining")
    if report.get("fixed_frontier") is not None:
        fixed = report["fixed_frontier"][-1]
        print(f"  Best fixed set: {fixed['worst_hypotheses']} remaining with {fixed['depth']} reading(s)"
              + (f" ({', '.join(fixed['probes'])})" if fixed["probes"] else ""))
    if report["next"]:
        action = report["next"]
        print(f"Next: {action['id']}  red lead {action['red']}, black lead {action['black']}")
        for branch in action["branches"]:
            label = _interval(branch["min_v"], branch["max_v"])
            then = f" -> probe {branch['then']}" if branch["then"] else ""
            print(f"  {label}: {', '.join(branch['remaining'])}{then}")
    elif len(report["remaining"]) > 1:
        print("No available sequence at this depth reduces worst-case ambiguity.")
    else:
        print("One declared hypothesis remains.")
    print(f"Model checked {report['corner_solves']} exact tolerance corners in {report['cell_count']} cells.")


def _plan(args):
    circuit = _circuit(args.circuit)
    depth = _depth(args.depth)
    planner = _planner(circuit, args)
    state, available, entries, mismatch = _observed(planner, args.read)
    result = {
        "title": circuit.title, "observations": entries, "contradiction_at": mismatch,
        "corner_solves": planner.analysis.corner_solves, "cell_count": len(planner.cells),
        "refined_parts": planner.analysis.refined_parts,
    }
    result.update(planner.plan(state, available, depth, compare_fixed=args.compare_fixed)
                  if state else {"remaining": [], "frontier": [], "next": None})
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        _plan_text(result)
    return 0 if state else 1


def _predict(args):
    circuit = _circuit(args.circuit)
    if args.ideal_meter:
        circuit = replace(circuit, meter=replace(circuit.meter, input_ohms=None))
    index = _probe_id(circuit, args.probe)
    analysis = analyze(circuit, max_corners=args.corner_limit)
    print(f"{clean(circuit.title)} | {args.probe}")
    print("Display bounds include the configured accuracy and rounding.")
    for cell in analysis.cells:
        item = circuit.hypotheses[cell.hypothesis]
        limits = cell.counts[index]
        if limits is None:
            print(f"  {item.id}: unknown (a lead lacks a reference)")
        else:
            lo, hi = map(circuit.meter.volts, limits)
            print(f"  {item.id}: {_interval(lo, hi)}")
    return 0


def _practice(args):
    circuit = _circuit(args.lesson)
    depth = _depth(args.depth, practice=True)
    planner = _planner(circuit, args)
    rng = random.Random(args.seed)
    index = rng.randrange(len(circuit.hypotheses))
    hidden = circuit.hypotheses[index]
    network = build_network(circuit, hidden)
    voltages = network.read(
        tuple(lo + Fraction(rng.randrange(256), 255) * (hi - lo)
              for lo, hi in (edge.value.bounds() for edge in network.edges)),
        circuit.meter,
    )

    print(clean(circuit.title))
    print("Identify the hidden assembly by choosing DC voltage measurements.")
    state, available = planner.initial, planner.probes
    taken = 0
    while planner.ambiguity(state) > 1 and available and taken < depth:
        proposed = planner.plan(state, available, depth - taken)["next"]
        options = {circuit.probes[i].id: i for i in bits(available)}
        if args.auto:
            if proposed is None:
                break
            selected = proposed["id"]
        else:
            print("\nStaying possible: " + ", ".join(planner.names(state)))
            print("Probes: " + ", ".join(f"{name} ({circuit.probes[i].red} to {circuit.probes[i].black})"
                                          for name, i in options.items()))
            try:
                selected = input("Take a reading, enter 'hint', or enter 'done' > ").strip()
            except EOFError:
                break
            if selected == "done":
                break
            if selected == "hint":
                hint = "Try " + proposed["id"] if proposed else "These probes cannot guarantee a smaller set at this depth"
                print(hint + ".")
                continue
            if selected not in options:
                print("Pick a probe from the available list.")
                continue

        probe = options[selected]
        before = set(planner.names(state))
        sampled = voltages[probe]
        if proposed and selected != proposed["id"]:
            print(f"The minimax plan starts with {proposed['id']}. Inspect the branches with 'plan'.")
        if sampled is None:
            print(f"{selected}: a lead is unreferenced here. No voltage inference was made.")
        else:
            count = math.floor(sampled / circuit.meter.resolution_v + Fraction(1, 2))
            state = planner.restrict(state, probe, count)
            if not state:
                raise ArithmeticError("the practice sample fell outside its certified tolerance model")
            print(f"{selected}: {circuit.meter.volts(count)} V")
            eliminated = sorted(before - set(planner.names(state)))
            if eliminated:
                print("  Ruled out: " + ", ".join(eliminated))
        available ^= 1 << probe
        taken += 1

    print("\nPossible after practice: " + ", ".join(planner.names(state)))
    print(f"Hidden assembly: {hidden.id}. {clean(hidden.description)}")
    print(f"Readings taken: {taken}")
    if circuit.lesson:
        print(clean(circuit.lesson))
    return 0


def _spice(args):
    circuit = _circuit(args.circuit)
    index = _probe_id(circuit, args.probe)
    hypothesis = next((item for item in circuit.hypotheses if item.id == args.hypothesis), None)
    if hypothesis is None:
        raise CircuitError(f"unknown hypothesis {args.hypothesis!r}")
    sys.stdout.write(nominal_deck(circuit, hypothesis, index))
    return 0


def _list(_args):
    for name in LESSONS:
        circuit = _circuit(name)
        print(f"{name}: {clean(circuit.title)}")
    return 0


def _export(args):
    sys.stdout.write(_lesson_json(args.lesson))
    return 0


def _search_options(parser):
    parser.add_argument("--depth", type=int, default=3, help="maximum further readings (default 3)")
    parser.add_argument("--refine", type=int, default=0, help="bisect up to four uncertain resistors")
    parser.add_argument("--corner-limit", type=int, default=12_000)
    parser.add_argument("--state-limit", type=int, default=40_000)


def _plan_options(parser):
    parser.add_argument("circuit", default="adaptive", nargs="?", help="built-in lesson or circuit JSON path")
    parser.add_argument("--read", action="append", default=[], metavar="PROBE=V", help="a prior displayed voltage")
    parser.add_argument("--compare-fixed", action="store_true", help="also optimize a fixed set of probes")
    parser.add_argument("--json", action="store_true", help="emit a machine-readable plan")
    _search_options(parser)
    parser.set_defaults(function=_plan)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="probeladder", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list built-in lessons").set_defaults(function=_list)

    demo = commands.add_parser("demo", help="run the adaptive-vs-fixed demonstration")
    _plan_options(demo)
    demo.set_defaults(compare_fixed=True)
    _plan_options(commands.add_parser("plan", help="choose the next reading in a circuit"))

    prediction = commands.add_parser("predict", help="compute display ranges for one probe")
    prediction.add_argument("circuit")
    prediction.add_argument("--probe", required=True)
    prediction.add_argument("--ideal-meter", action="store_true", help="turn off input loading")
    prediction.add_argument("--corner-limit", type=int, default=12_000)
    prediction.set_defaults(function=_predict)

    practice = commands.add_parser("practice", help="diagnose a hidden fault in the terminal")
    practice.add_argument("lesson", choices=LESSONS, nargs="?", default="adaptive")
    practice.add_argument("--seed", type=int, default=5, help="repeat a hidden case")
    practice.add_argument("--auto", action="store_true", help="play the minimax plan")
    _search_options(practice)
    practice.set_defaults(function=_practice)

    spice = commands.add_parser("spice", help="export a nominal SPICE operating-point netlist")
    spice.add_argument("circuit")
    spice.add_argument("--hypothesis", required=True)
    spice.add_argument("--probe", required=True)
    spice.set_defaults(function=_spice)

    export = commands.add_parser("export", help="print a built-in circuit as editable JSON")
    export.add_argument("lesson", choices=LESSONS)
    export.set_defaults(function=_export)

    if argv is None:
        argv = sys.argv[1:]
    args = parser.parse_args(argv or ["demo"])
    try:
        return args.function(args)
    except (OSError, ValueError) as error:
        print("probeladder: " + clean(str(error)), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
