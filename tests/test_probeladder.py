from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path

from benchmarks.oracles import check_electronics, check_planner, explicit_loaded_read
from probeladder.envelopes import Analysis, Cell, analyze
from probeladder.model import CircuitError, Meter, from_json, load, number, parse
from probeladder.physics import build_network
from probeladder.planner import Planner


ROOT = Path(__file__).resolve().parents[1]
LESSONS = ROOT / "probeladder" / "lessons"


def read_case(name):
    return load(LESSONS / (name + ".json"))


def raw_case(name):
    return json.loads((LESSONS / (name + ".json")).read_text(encoding="utf-8"))


def planner(name, refine=0):
    circuit = read_case(name)
    return Planner(circuit, analyze(circuit, refine=refine))


class ModelTests(unittest.TestCase):
    def test_engineering_suffixes_are_exact(self):
        self.assertEqual(number("4.7k", "test"), F(4700))
        self.assertEqual(number("1M", "test"), F(1_000_000))
        self.assertEqual(number("1m", "test"), F(1, 1000))
        self.assertEqual(number("-300µ", "test"), F(-3, 10_000))

    def test_decimal_numbers_from_json_are_exact(self):
        serialized = (LESSONS / "bridge.json").read_text(encoding="utf-8")
        decoded = from_json(serialized.replace('"0.001"', "0.001"))
        self.assertEqual(decoded.meter.resolution_v, F(1, 1000))

    def test_reject_duplicate_keys(self):
        with self.assertRaisesRegex(CircuitError, "duplicate JSON key"):
            from_json('{"title":"a","title":"b"}')

    def test_reject_nan(self):
        with self.assertRaisesRegex(CircuitError, "invalid JSON number"):
            from_json('{"a":NaN}')

    def test_invalid_tolerance_and_resistance(self):
        for values in ({"ohms": 0}, {"ohms": True}, {"tolerance_pct": 100}, {"tolerance_pct": -1}):
            with self.subTest(values=values):
                raw = raw_case("bridge")
                raw["resistors"][0].update(values)
                with self.assertRaises(CircuitError):
                    parse(raw)

    def test_unknown_nodes_and_fault_parts(self):
        raw = raw_case("bridge")
        raw["hypotheses"][1]["changes"]["Rmiss"] = "short"
        with self.assertRaisesRegex(CircuitError, "not a known resistor"):
            parse(raw)
        raw = raw_case("bridge")
        raw["probes"][0]["red"] = "GHOST"
        with self.assertRaisesRegex(CircuitError, "known nodes"):
            parse(raw)

    def test_reverse_probe_duplicates(self):
        raw = raw_case("bridge")
        raw["probes"].append({"id": "reverse", "red": "0", "black": "L"})
        with self.assertRaisesRegex(CircuitError, "duplicates"):
            parse(raw)

    def test_rounding_ties_include_both_signs(self):
        meter = Meter(None, F(1, 10), F(0), 0)
        self.assertEqual(meter.possible_counts(F(1, 20), F(1, 20)), (0, 1))
        self.assertEqual(meter.possible_counts(F(-1, 20), F(-1, 20)), (-1, 0))
        self.assertEqual(meter.possible_counts(F(149, 1000), F(149, 1000)), (1, 1))

    def test_meter_resolution_required_for_observations(self):
        meter = read_case("adaptive").meter
        self.assertEqual(meter.exact_count(F(1641, 1000)), 1641)
        self.assertEqual(meter.volts(-12), "-0.012")
        with self.assertRaisesRegex(CircuitError, "exact multiple"):
            meter.exact_count(F(1, 10_000))


class ElectricalTests(unittest.TestCase):
    def test_loaded_equal_resistors_exact_closed_form(self):
        circuit = read_case("loading")
        first, second = circuit.hypotheses
        meter = circuit.meter
        for expected, hypothesis, nominal in ((F(50, 21), first, F(1_000_000)),
                                               (F(5, 3), second, F(10_000_000))):
            network = build_network(circuit, hypothesis)
            self.assertEqual(network.read((nominal, nominal), meter)[0], expected)
            self.assertEqual(network.read((nominal, nominal), replace(meter, input_ohms=None))[0], F(5, 2))

    def test_differential_probe_matches_explicit_shunt(self):
        circuit = read_case("bridge")
        hypothesis = circuit.hypotheses[1]
        network = build_network(circuit, hypothesis)
        selected = tuple(edge.value.ohms for edge in network.edges)
        value = network.read(selected, circuit.meter)[2]
        edges = tuple((edge.a, edge.b, r) for edge, r in zip(network.edges, selected))
        self.assertLess(value, 0)
        self.assertEqual(value, explicit_loaded_read(network.rails, edges, circuit.probes[2], circuit.meter.input_ohms))

    def test_open_and_short_can_be_indistinguishable(self):
        circuit = read_case("ambiguous")
        rows = analyze(circuit).cells
        self.assertEqual(rows[1].voltages[0], (F(0), F(0)))
        self.assertEqual(rows[1].counts, rows[2].counts)

    def test_floating_probe_is_unknown(self):
        raw = raw_case("ambiguous")
        raw["hypotheses"].append({
            "id": "floating", "description": "Both connections open",
            "changes": {"R1": "open", "R2": "open"},
        })
        result = analyze(parse(raw))
        self.assertEqual(result.cells[-1].voltages, (None,))
        self.assertEqual(result.cells[-1].counts, (None,))

    def test_conflicting_ideal_rails_fail_validation(self):
        raw = raw_case("ambiguous")
        raw["hypotheses"][0]["changes"] = {"R1": "short", "R2": "short"}
        with self.assertRaisesRegex(CircuitError, "shorts ideal rails"):
            analyze(parse(raw))

    def test_corner_cap_fails_before_solving(self):
        with self.assertRaisesRegex(CircuitError, "256 exact corner"):
            analyze(read_case("adaptive"), max_corners=255)

    def test_adjacent_cells_share_exact_boundary_solves(self):
        result = analyze(read_case("shared-tolerance"), refine=1)
        self.assertEqual((len(result.cells), result.corner_solves), (4, 6))
        self.assertEqual(result.refined_parts["correct-tail"], ("R1",))

    def test_random_nodal_solutions_match_loaded_oracle(self):
        result = check_electronics(14, random.Random(7))
        self.assertGreater(result["direct_loaded_solves_checked"], 200)


class PlanningTests(unittest.TestCase):
    def test_two_adaptive_vs_three_fixed_readings(self):
        problem = planner("adaptive")
        adaptive = problem.plan(problem.initial, problem.probes, 3, compare_fixed=True)
        self.assertEqual(adaptive["frontier"][-1], {"depth": 2, "worst_hypotheses": 1, "first_probe": "a"})
        self.assertEqual(adaptive["fixed_frontier"][-1]["depth"], 3)
        self.assertEqual([item["then"] for item in adaptive["next"]["branches"]], ["b", "c"])

    def test_fixed_two_readings_cannot_guarantee_unique_hypothesis(self):
        problem = planner("adaptive")
        item = problem.plan(problem.initial, problem.probes, 2, compare_fixed=True)
        self.assertEqual(item["fixed_frontier"][-1]["worst_hypotheses"], 2)

    def test_single_differential_probe_can_resolve_bridge(self):
        problem = planner("bridge")
        self.assertEqual(problem.plan(problem.initial, problem.probes, 1)["next"]["id"], "bridge")

    def test_no_forced_guess_when_faults_alias(self):
        problem = planner("ambiguous")
        surviving = problem.restrict(problem.initial, 0, 0)
        self.assertEqual(problem.names(surviving), ["upper-open", "lower-short"])

    def test_refinement_eliminates_incompatible_joint_readings(self):
        results = []
        for refine in (0, 1):
            problem = planner("shared-tolerance", refine=refine)
            result = problem.restrict(problem.initial, 0, 3200)
            results.append(problem.names(problem.restrict(result, 1, 1599)))
        self.assertEqual(results, [["correct-tail", "wrong-tail"], ["correct-tail"]])

    def test_unknown_survives_outside_every_constrained_branch(self):
        circuit = read_case("loading")
        data = Analysis((Cell(0, ((2, 3),), (None,)), Cell(1, (None,), (None,))), 0, {})
        problem = Planner(circuit, data)
        intervals = [(branch.lower, branch.upper, problem.names(branch.survivors))
                     for branch in problem.partition(problem.initial, 0)]
        self.assertEqual(intervals, [(None, 1, ["ten-meg"]), (2, 3, ["one-meg", "ten-meg"]),
                                     (4, None, ["ten-meg"])])

    def test_state_cap_does_not_claim_optimality(self):
        circuit = read_case("adaptive")
        problem = Planner(circuit, analyze(circuit), max_states=1)
        with self.assertRaisesRegex(CircuitError, "search exceeded"):
            problem.plan(problem.initial, problem.probes, 3)

    def test_small_random_instances_match_brute_measurement_search(self):
        result = check_planner(80, random.Random(42))
        self.assertGreater(result["probe_budgets_matched"], 250)


class CLITests(unittest.TestCase):
    def run_cli(self, *args, input=None):
        return subprocess.run([sys.executable, "-m", "probeladder", *map(str, args)], cwd=ROOT,
                              capture_output=True, encoding="utf-8", check=False, input=input)

    def test_default_command_runs_demo(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Best fixed set: 1 remaining with 3", result.stdout)
        self.assertIn("Up to 2 adaptive reading(s) -> at most 1", result.stdout)

    def test_export_and_open_json_file(self):
        with tempfile.TemporaryDirectory() as path:
            file = Path(path) / "a circuit.json"
            file.write_text(self.run_cli("export", "bridge").stdout, encoding="utf-8")
            result = self.run_cli("plan", file, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["next"]["id"], "bridge")

    def test_inconsistent_reading_reports_mismatch(self):
        result = self.run_cli("plan", "adaptive", "--read", "a=9", "--json")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["contradiction_at"], "a")
        self.assertEqual(report["remaining"], [])

    def test_repeated_or_nonrepresentable_readings_fail(self):
        for arguments in (("--read", "a=0", "--read", "a=0"), ("--read", "a=1.6411")):
            result = self.run_cli("plan", "adaptive", *arguments)
            self.assertEqual(result.returncode, 2, result.stderr)

    def test_practice_automated_and_interactive(self):
        for result in (self.run_cli("practice", "--seed", "12", "--auto"),
                       self.run_cli("practice", "--seed", "12", input="hint\na\nc\n")):
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Hidden assembly: a-c-high", result.stdout)
            self.assertIn("Readings taken: 2", result.stdout)

    def test_prediction_comparison(self):
        result = self.run_cli("predict", "loading", "--probe", "out", "--ideal-meter")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("2.472 to 2.529 V"), 2)

    def test_spice_export_includes_the_physical_load(self):
        result = self.run_cli("spice", "loading", "--hypothesis", "ten-meg", "--probe", "out")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Rmeter n2 0 10000000", result.stdout)
        self.assertIn("Eprobe probe_v 0 n2 0 1", result.stdout)
        self.assertTrue(result.stdout.endswith(".op\n.end\n"))
