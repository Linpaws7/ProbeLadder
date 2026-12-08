# Circuit JSON format

Start with `python -m probeladder export bridge` for a complete file. The input is UTF-8 JSON with a versioned schema. Component and probe IDs are case-sensitive.

```json
{
  "schema": 1,
  "title": "Divider",
  "rails": {"0": 0, "VCC": 5},
  "resistors": [
    {"id": "R1", "a": "VCC", "b": "OUT", "ohms": "10k", "tolerance_pct": 1},
    {"id": "R2", "a": "OUT", "b": "0", "ohms": "10k", "tolerance_pct": 1}
  ],
  "meter": {"input_ohms": "10M", "resolution_v": "0.001", "accuracy_pct": 0.1, "counts": 1},
  "probes": [{"id": "out", "red": "OUT", "black": "0"}],
  "hypotheses": [
    {"id": "healthy", "description": "Both resistors within tolerance.", "changes": {}},
    {"id": "open-top", "description": "R1 has failed open.", "changes": {"R1": "open"}},
    {"id": "wrong-top", "description": "R1 is the wrong value.", "changes": {"R1": {"ohms": "22k", "tolerance_pct": 1}}}
  ]
}
```

- **Rails** map fixed node potentials in volts. A conventional ground node is named `0` with value zero. The input can also represent negative fixed potentials.
- **Resistors** have endpoints, nominal resistance in ohms, and optional percent tolerance. A tolerance of `1` means ±1%. The default tolerance is zero. Each rated resistor varies independently inside its declared interval.
- **Meter** has resistance in ohms or `null` for an ideal input, the voltage per displayed count, an accuracy percent, and an integral additional count bound. The model applies the percent error to the loaded DC voltage, then allows rounding to the nearest display count. If a datasheet already folds rounding into its digit allowance, the extra rounding in this model is conservative. Use the instrument range and calibration appropriate to the circuit.
- **Probes** specify both leads. The engine treats a reversed probe as the same test with opposite polarity, and rejects duplicates. Record displayed readings with `--read out=2.499` in volts. Every reading must be on the selected meter's display grid.
- **Hypotheses** specify complete alternative fault scenarios. An empty change map represents the base circuit. Use `"open"`, `"short"`, or a replacement resistor object containing `ohms` and optional `tolerance_pct`. Omitted replacement tolerance defaults to zero. A hypothesis may change multiple parts.
- **Lesson** is optional text displayed after terminal practice for bundled circuits.

Accepted engineering prefixes include `p`, `n`, `u`, `µ`, `m`, `k`, `M`, and `G`. For example, `"4.7k"` means 4700 in the base unit and `"500u"` means 0.0005. Scientific notation is accepted.

## Using the planner

`--depth` sets the maximum number of further probes. `--refine` bisects up to four uncertain resistors using their relative tolerances as the selection heuristic. A higher value can reduce uncertainty shared across probes. It may also require more exact circuit solves and planning states.

`--compare-fixed` computes the best nonadaptive set for the same depth. It supports up to ten remaining probes. The adaptive planner accepts up to 16. If a configured calculation limit is reached, the CLI returns an error with the exceeded limit. No optimum is reported for an incomplete search.

The exit statuses are 0 for a completed analysis, 1 for observations that contradict every declared hypothesis, and 2 for invalid input or an exceeded calculation limit. A completed analysis may still leave several possible faults. The JSON report shows how the maximum remaining fault count changes with the number of readings. It includes the inclusive voltage bounds and following probe on each branch. A null bound covers the corresponding open-ended range.

## SPICE check

`python -m probeladder spice bridge --hypothesis left-top-high --probe bridge` produces a nominal operating-point deck. Its node aliases appear in comments. Input-resistance loading is represented by `Rmeter`, and an ideal sensing source writes the differential to `probe_v`. Compare `v(probe_v)` against the center prediction with the same component values and meter. The exported deck represents one configuration. The CLI planner separately computes the continuous tolerance bounds and instrument display intervals.

To reproduce the optional external benchmark, install the pinned EEcircuit engine in a separate folder. These commands require Node.js and npm. ProbeLadder itself runs with Python alone.

```sh
npm install --prefix .tmp-spice --no-audit eecircuit-engine@1.9.0
python -m benchmarks.spice_check .tmp-spice/node_modules/eecircuit-engine/dist/eecircuit-engine.mjs
```

[EEcircuit engine](https://github.com/eelab-dev/EEcircuit-engine)
