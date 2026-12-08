# Method and limits

## A loaded voltage with one nodal solve

The positive-resistance topology defines a conductance matrix $A$ on nodes connected to an ideal DC reference. Kirchhoff's current law gives $Ax=b$. Opens remove edges. Shorts contract nodes before the solve. A contraction that joins distinct ideal rail voltages is rejected. A probe touching an unreferenced node is carried as unknown unless both leads are the same contracted node.

For a probe with free-node incidence vector $u$, the unloaded differential is $v_0$. Its Thevenin resistance is $u^{\mathsf T} A^{-1}u$. Thus a meter of resistance $R_m$ reads

$$
v_m = v_0\frac{R_m}{R_m + u^{\mathsf T} A^{-1}u}.
$$

The solver reuses the same exact inverse and open-circuit voltages for all probes at one tolerance corner. It avoids solving a separate nodal system for each loaded probe.

## Exact single-reading envelopes

Fix one topology, one probe, and all resistors except one. Let that resistor's conductance vary by $\delta$ from a reference conductance in its positive interval. The nodal system, including a finite meter resistor when specified, changes by $\delta uu^{\mathsf T}$ in the matrix and $\delta \alpha u$ on the right-hand side. The rank-one inverse update gives

$$
x(\delta) = x_0 + \frac{\delta(\alpha-u^{\mathsf T}x_0)}{1+\delta u^{\mathsf T}A_0^{-1}u} A_0^{-1}u.
$$

The denominator stays positive because the referenced conductance matrix remains positive definite. Each voltage difference is a fractional-linear function of $\delta$, so it is monotone or constant as that conductance changes with the others fixed. Resistance is a monotone transform of conductance. Moving each coordinate to an endpoint in turn therefore attains the minimum or maximum at a vertex of the resistance box. The implementation computes the vertices using rational arithmetic. It includes input resistance and signed probe order in the calculation.

For one loaded voltage range, the program expands the endpoints for bounded accuracy and digit error. It then selects all integer display counts whose half-step rounding bins intersect that expanded range. An exact halfway point can map to either neighboring count. The positive and negative endpoint expansions are monotone when the percentage error is below 100%.

## Multiple readings retain shared tolerance cells

Every hypothesis owns one or more closed boxes over the same underlying resistances. Each cell holds a display interval for each probe. One observation eliminates any cell whose interval excludes that reading. Later readings are checked against the same surviving cells.

A box of per-probe intervals may admit combinations that the physical circuit cannot produce jointly. Consequently the model may keep a fault that a sharper calculation could eliminate. It cannot eliminate a true modeled fault solely because of this over-approximation. Bisecting a resistance interval preserves the parent box while narrowing the per-probe intervals inside it. Shared boundary corners are solved once. An unreferenced probe provides no voltage restriction for its hypothesis.

## Optimal plans for the retained model

A search state contains the surviving cells, unused probes, and a budget of further measurements. For each available probe, sweep the sorted endpoints of its integer display ranges. Each resulting segment gives the same successor cell set. Display grids can be large, so the algorithm visits segments instead of every reading.

The minimax objective is the number of distinct fault hypotheses left in the worst successor. At depth zero the cost is the number currently alive. At positive depth the search takes the better of stopping or choosing a probe that minimizes the maximum optimal successor cost. The solver records depth thresholds where the guarantee improves. Ties between probe IDs follow their input order. The fixed baseline exhaustively evaluates available probe subsets without choosing later probes from earlier outcomes.

Corner enumeration and minimax planning have exponential worst cases. The default limits are 12,000 distinct circuit vertices and 40,000 search states. Circuit input is capped at 24 nodes, 32 resistors, 24 hypotheses and 16 probes. These limits suit small teaching and troubleshooting models.

## Prior work and scope

Published analog fault diagnosis already studies test-point selection and tolerance-aware ambiguity. Multimeter tutors already teach virtual probing. ProbeLadder's specific contribution is the combination of exact loaded DC display bounds, adaptive minimax probe selection, and shared tolerance cells inside an editable teaching CLI. [Entropy-based analog test-point selection](https://doi.org/10.1155/2014/259430) · [Series circuit troubleshooting tutor](https://ecc-multimeter.scotthanneman.com/series)

The model assumes fixed rail voltages, independent bounded component tolerances and an unchanged assembly across readings. It covers passive linear resistors in steady state. Device nonlinearities, supply droop, transients, lead leakage and undocumented faults require additional models. The benchmark checks simulated circuit calculations and planner decisions.
