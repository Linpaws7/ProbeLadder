"""Cross-check the bundled nominal decks with the optional EEcircuit ngspice engine."""

from __future__ import annotations

import argparse
import json
import math
import subprocess
from pathlib import Path

from probeladder.__main__ import LESSONS, _circuit
from probeladder.physics import build_network
from probeladder.spice import nominal_deck


NODE_PROGRAM = """
import { pathToFileURL } from 'node:url';
const { Simulation } = await import(pathToFileURL(process.argv[1]).href);
let data = "";
process.stdin.setEncoding("utf-8");
for await (const chunk of process.stdin) data += chunk;
const engine = new Simulation();
await engine.start();
const values = [];
let version;
for (const deck of JSON.parse(data)) {
  engine.setNetList(deck);
  const result = await engine.runSim();
  const voltage = result.data.find(item => item.name === "v(probe_v)");
  if (!voltage || voltage.values.length !== 1) throw Error("Invalid operating point");
  version = result.header.match(/Command:\\s+(ngspice-[^,]+)/)?.[1] ?? "ngspice";
  values.push(voltage.values[0]);
}
process.stdout.write(JSON.stringify({version, values}), () => process.exit(0));
"""


def cases():
    for lesson in LESSONS:
        circuit = _circuit(lesson)
        for hypothesis in circuit.hypotheses:
            network = build_network(circuit, hypothesis)
            expected = network.read(tuple(edge.value.ohms for edge in network.edges), circuit.meter)
            for index, value in enumerate(expected):
                if value is not None:
                    yield (
                        f"{lesson}/{hypothesis.id}/{circuit.probes[index].id}",
                        nominal_deck(circuit, hypothesis, index), float(value),
                    )


def run(module):
    checks = list(cases())
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", NODE_PROGRAM, str(module.resolve())],
        input=json.dumps([deck for _, deck, _ in checks]), encoding="utf-8",
        capture_output=True, check=True, timeout=120,
    )
    result = json.loads(proc.stdout)
    worst = 0.0
    for (case, _, predicted), measured in zip(checks, result["values"], strict=True):
        if not math.isclose(predicted, measured, rel_tol=1e-9, abs_tol=1e-10):
            raise AssertionError(f"{case}: exact solver {predicted}, ngspice {measured}")
        worst = max(worst, abs(predicted - measured))
    return {"engine": result["version"], "nominal_operating_points": len(checks),
            "maximum_absolute_difference_v": worst}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine_module", type=Path, help="path to the eecircuit-engine ESM entry file")
    args = parser.parse_args()
    print(json.dumps(run(args.engine_module), indent=2))


if __name__ == "__main__":
    main()
