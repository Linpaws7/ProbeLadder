# ProbeLadder lessons

The supplied circuits are original simulations with 5 V fixed supplies. A voltmeter reading is the red lead potential minus the black lead potential. For the three-divider example, `A`, `B` and `C` are labeled junctions between an upper resistor connected to `VCC` and a lower resistor connected to `0`.

## Three dividers, two readings

```sh
python -m probeladder demo
python -m probeladder practice adaptive
```

Each lower resistor is 10 kΩ. The three upper resistors are 20 kΩ in the base assembly. A wrong 10 kΩ upper resistor raises that junction from roughly 1.67 V to 2.5 V. The ranges in the output include the parts and instrument bounds.

```mermaid
flowchart TD
    A{"Measure A to ground"}
    B{"Measure B to ground"}
    C{"Measure C to ground"}
    A -->|"1.641–1.691 V"| B
    A -->|"2.470–2.527 V"| C
    B -->|"Low"| D["As designed"]
    B -->|"High"| E["B high"]
    C -->|"Low"| F["A high"]
    C -->|"High"| G["A and C high"]
```

| Assembly | A | B | C |
| --- | --- | --- | --- |
| As designed | Low | Low | Low |
| B high | Low | High | Low |
| A high | High | Low | Low |
| A and C high | High | Low | High |

Any fixed two columns leave identical rows. An adaptive second measurement selects the column that separates the two surviving hypotheses.

## Read across the bridge

```sh
python -m probeladder plan bridge --depth 1
```

Build the model mentally as two parallel dividers, each starting at 5 V and ending at ground. Both use two 10 kΩ resistors in the balanced hypothesis. The left junction is `L` and the right junction is `R`. In the two fault hypotheses, exactly one upper resistor is 11 kΩ. Increasing an upper resistor pulls its junction voltage down. Reading `L − R` makes the direction of the imbalance observable.

## Compare the same divider with two meters

```sh
python -m probeladder predict loading --probe out
python -m probeladder predict loading --probe out --ideal-meter
```

Both assemblies have equal upper and lower resistances, so each ideally reads half of 5 V. With a 10 MΩ input, the meter becomes a parallel path across the lower resistor. The nominal output is about 2.381 V for two 1 MΩ parts and 1.667 V for two 10 MΩ parts. The CLI reports ranges around these values.

## Track the same resistor across measurements

```sh
python -m probeladder plan shared-tolerance --read a=3.200 --read b=1.599
python -m probeladder plan shared-tolerance --read a=3.200 --read b=1.599 --refine 1
```

R1 connects 5 V to A and may vary by 30%. R2 connects A to B. R3 connects B to ground and is either 10 kΩ or 8.2 kΩ under the declared faults. Using a single interval per probe leaves both hypotheses for these readings. Splitting the R1 tolerance range excludes the 8.2 kΩ hypothesis because its two readings cannot share either half of R1's range.

## Know when the model cannot choose

```sh
python -m probeladder plan ambiguous --read out=0.000
```

The open upper resistor leaves the lower resistor pulling the output to ground. A shorted lower resistor also puts the output at ground. Both survive that reading. This example makes explicit that a correct measurement can be insufficient for a unique diagnosis.
