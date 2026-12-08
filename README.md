# ProbeLadder

**Which multimeter reading should you take next?**

ProbeLadder diagnoses small passive DC circuits in the terminal. Give it a resistor network, possible faults, and the probes you can reach. It calculates the display ranges under the declared tolerances and finds a measurement plan that minimizes the worst-case number of faults left.

## Try it in one command

From the project folder with Python 3.10 or later:

```sh
python -m probeladder
```

The first exercise guarantees a diagnosis in **two adaptive readings**. Every fixed pair leaves an ambiguous outcome, so a fixed plan needs three.

```text
Next: a  red lead A, black lead 0
  1.641 to 1.691 V: as-designed, b-high -> probe b
  2.470 to 2.527 V: a-high, a-c-high -> probe c
```

Try a hidden case yourself with `python -m probeladder practice adaptive`. Choose a probe, ask for a hint, or reveal the fault after making your measurements. It runs offline with the standard library. On Windows, use `py -3` if needed.

## Learn by comparing cases

| Lesson | What the tool demonstrates |
| --- | --- |
| `adaptive` | Choose the second reading after seeing the first. Compare with the best fixed probe set. |
| `bridge` | A differential measurement separates three faults in one reading. Either node-to-ground measurement leaves a tie. |
| `loading` | Two dividers have the same ideal ratio and different loaded readings. Compare the ranges with and without meter input resistance. |
| `shared-tolerance` | A pair of readings rules out a fault when both must fit one shared resistor value. |
| `ambiguous` | An open upper resistor and a shorted lower resistor both give 0 V in the specified circuit. |

[Worked lessons and wiring](docs/lessons.md)

## Use your own circuit

```sh
python -m probeladder export adaptive > circuit.json
python -m probeladder plan circuit.json --read a=1.664 --compare-fixed
python -m probeladder plan circuit.json --depth 2 --json
python -m probeladder spice loading --hypothesis ten-meg --probe out > loaded.cir
```

The planner supports two arbitrary probe leads, resistor tolerances, open circuits, ideal shorts, wrong-value substitutions, and fixed DC rails. The meter model includes finite input resistance, accuracy, display resolution, and rounding. Matching multiple observations can refine a shared tolerance range. If the model leaves multiple viable faults, the CLI reports them.

The SPICE export represents the selected hypothesis at its nominal resistor values, with the selected meter connected. Inspect `v(probe_v)` after the operating point. [Circuit input format](docs/format.md) · [ngspice operating point](https://nmg.gitlab.io/ngspice-manual/analysesandoutputcontrol_batchmode/analyses/op_operatingpointanalysis.html)

Install the `probeladder` command with `python -m pip install .`. The project has zero runtime dependencies.

## Verification

```sh
python -m unittest discover -s tests
python -m benchmarks.oracles
```

The seeded check compared 6,780 loaded-voltage results against an independent solve that inserts the meter as a physical resistor. It also matched an exhaustive reading enumerator on 1,598 probe budgets across 400 planning cases. An additional ngspice 45.2 check agreed on all 30 nominal operating points from the bundled lessons. [Oracle results](benchmarks/results.json) · [SPICE results](benchmarks/spice-results.json)

The package targets simulation and benchtop learning on small passive DC networks. The optimality guarantee applies to the supplied hypotheses, the declared instrument model, and the conservative joint tolerance envelope. [Method, prior work and limits](docs/method.md)

[MIT license](LICENSE)
