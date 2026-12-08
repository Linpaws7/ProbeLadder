"""Input contract and exact numerical types for passive DC experiments."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path


class CircuitError(ValueError):
    """A circuit, observation or computation falls outside the supported model."""


NUMBER = re.compile(r"^([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)([pnumkKMGµ]?)$")
IDENTIFIER = re.compile(r"^[A-Za-z0-9_+.-]{1,50}$")
SCALE = {
    "p": Fraction(1, 10**12), "n": Fraction(1, 10**9), "u": Fraction(1, 10**6),
    "µ": Fraction(1, 10**6), "m": Fraction(1, 1000), "": Fraction(1),
    "k": Fraction(1000), "K": Fraction(1000), "M": Fraction(10**6), "G": Fraction(10**9),
}


def number(value, field):
    if type(value) not in (str, int, float, Decimal):
        raise CircuitError(f"{field} must be a decimal or an engineering value such as 4.7k")
    raw = str(value).strip()
    match = NUMBER.fullmatch(raw) if len(raw) < 64 else None
    if match is None:
        raise CircuitError(f"{field} has an invalid number {raw!r}")
    try:
        decimal = Decimal(match[1])
        if not -24 <= decimal.adjusted() <= 24 or decimal.as_tuple().exponent < -24:
            raise CircuitError(f"{field} is outside the supported numeric precision")
        return Fraction(decimal) * SCALE[match[2]]
    except InvalidOperation as error:
        raise CircuitError(f"{field} has an invalid decimal") from error


def percent(value, field):
    raw = value[:-1] if isinstance(value, str) and value.endswith("%") else value
    result = number(raw, field) / 100
    if not 0 <= result < 1:
        raise CircuitError(f"{field} must be at least 0% and below 100%")
    return result


def _object(value, field, required, optional=()):
    if not isinstance(value, dict):
        raise CircuitError(f"{field} must be an object")
    missing = set(required) - value.keys()
    unexpected = value.keys() - set(required) - set(optional)
    if missing or unexpected:
        raise CircuitError(f"{field} has missing fields {sorted(missing)} or unknown fields {sorted(unexpected)}")
    return value


def _list(value, field, limit):
    if not isinstance(value, list) or not 1 <= len(value) <= limit:
        raise CircuitError(f"{field} must contain between 1 and {limit} entries")
    return value


def _id(value, field):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise CircuitError(f"{field} must be an identifier of up to 50 letters, digits, _, +, . or -")
    return value


def _description(value, field):
    if not isinstance(value, str) or not value.strip() or len(value) > 700:
        raise CircuitError(f"{field} must be nonempty text of at most 700 characters")
    return value


def _positive(value, field):
    result = number(value, field)
    if result <= 0:
        raise CircuitError(f"{field} must be positive")
    return result


def _unique(items, field):
    if len({item.id for item in items}) != len(items):
        raise CircuitError(f"{field} has duplicate IDs")


@dataclass(frozen=True)
class Resistance:
    ohms: Fraction
    tolerance: Fraction
    kind: str = "resistive"

    def bounds(self):
        return self.ohms * (1 - self.tolerance), self.ohms * (1 + self.tolerance)


OPEN = Resistance(Fraction(0), Fraction(0), "open")
SHORT = Resistance(Fraction(0), Fraction(0), "short")


@dataclass(frozen=True)
class Resistor:
    id: str
    a: str
    b: str
    value: Resistance


@dataclass(frozen=True)
class Probe:
    id: str
    red: str
    black: str


@dataclass(frozen=True)
class Hypothesis:
    id: str
    description: str
    changes: dict[str, Resistance]


@dataclass(frozen=True)
class Meter:
    input_ohms: Fraction | None
    resolution_v: Fraction
    accuracy: Fraction
    counts: int

    def possible_counts(self, lower, upper):
        """Inclusive integer display range with either result allowed on a tie."""
        from math import ceil, floor

        half = Fraction(1, 2)
        step = self.resolution_v
        return (
            ceil((lower - self.accuracy * abs(lower)) / step - self.counts - half),
            floor((upper + self.accuracy * abs(upper)) / step + self.counts + half),
        )

    def exact_count(self, value):
        steps = value / self.resolution_v
        if steps.denominator != 1:
            raise CircuitError("the reading must be an exact multiple of the meter resolution")
        return steps.numerator

    def volts(self, count):
        voltage = count * self.resolution_v
        denominator = self.resolution_v.denominator
        powers = []
        for prime in (2, 5):
            power = 0
            while denominator % prime == 0:
                denominator //= prime
                power += 1
            powers.append(power)
        if denominator != 1:
            return str(voltage)
        places = max(powers)
        factor = 10**places
        magnitude = abs(voltage.numerator) * factor // voltage.denominator
        whole, decimal = divmod(magnitude, factor)
        sign = "-" if count < 0 else ""
        return f"{sign}{whole}.{decimal:0{places}d}" if places else f"{sign}{whole}"


@dataclass(frozen=True)
class Circuit:
    title: str
    rails: dict[str, Fraction]
    resistors: tuple[Resistor, ...]
    probes: tuple[Probe, ...]
    hypotheses: tuple[Hypothesis, ...]
    meter: Meter
    lesson: str | None = None


def _resistance(ohms, tolerance, loc):
    return Resistance(_positive(ohms, loc + ".ohms"), percent(tolerance, loc + ".tolerance_pct"))


def _parse_meter(raw):
    loc = "meter"
    value = _object(raw, loc, ("input_ohms", "resolution_v", "accuracy_pct", "counts"))
    impedance = value["input_ohms"]
    counts = value["counts"]
    if type(counts) is not int or not 0 <= counts <= 1000:
        raise CircuitError("meter.counts must be an integer from 0 to 1000")
    return Meter(
        None if impedance is None else _positive(impedance, loc + ".input_ohms"),
        _positive(value["resolution_v"], loc + ".resolution_v"),
        percent(value["accuracy_pct"], loc + ".accuracy_pct"),
        counts,
    )


def _parse_resistors(raw):
    result = []
    for i, item in enumerate(_list(raw, "resistors", 32)):
        loc = f"resistors[{i}]"
        value = _object(item, loc, ("id", "a", "b", "ohms"), ("tolerance_pct",))
        a, b = _id(value["a"], loc + ".a"), _id(value["b"], loc + ".b")
        if a == b:
            raise CircuitError(f"{loc} must connect two distinct nodes")
        result.append(Resistor(
            _id(value["id"], loc + ".id"), a, b,
            _resistance(value["ohms"], value.get("tolerance_pct", 0), loc),
        ))
    _unique(result, "resistors")
    return tuple(result)


def _parse_probes(raw, nodes):
    result = []
    used_pairs = set()
    for i, item in enumerate(_list(raw, "probes", 16)):
        loc = f"probes[{i}]"
        value = _object(item, loc, ("id", "red", "black"))
        red, black = _id(value["red"], loc + ".red"), _id(value["black"], loc + ".black")
        pair = frozenset((red, black))
        if red not in nodes or black not in nodes or red == black:
            raise CircuitError(f"{loc} must connect two distinct known nodes")
        if pair in used_pairs:
            raise CircuitError(f"{loc} duplicates an existing probe pair")
        used_pairs.add(pair)
        result.append(Probe(_id(value["id"], loc + ".id"), red, black))
    _unique(result, "probes")
    return tuple(result)


def _parse_hypotheses(raw, components):
    result = []
    for i, item in enumerate(_list(raw, "hypotheses", 24)):
        loc = f"hypotheses[{i}]"
        value = _object(item, loc, ("id", "description", "changes"))
        raw_changes = value["changes"]
        if not isinstance(raw_changes, dict):
            raise CircuitError(f"{loc}.changes must be an object")
        changes = {}
        for component, change in raw_changes.items():
            field = f"{loc}.changes.{component}"
            if component not in components:
                raise CircuitError(f"{field} is not a known resistor")
            if change == "open":
                changes[component] = OPEN
            elif change == "short":
                changes[component] = SHORT
            else:
                item = _object(change, field, ("ohms",), ("tolerance_pct",))
                changes[component] = _resistance(item["ohms"], item.get("tolerance_pct", 0), field)
        result.append(Hypothesis(
            _id(value["id"], loc + ".id"),
            _description(value["description"], loc + ".description"), changes,
        ))
    _unique(result, "hypotheses")
    return tuple(result)


def parse(raw):
    source = _object(raw, "circuit", ("schema", "title", "rails", "resistors", "meter", "probes", "hypotheses"), ("lesson",))
    if type(source["schema"]) is not int or source["schema"] != 1:
        raise CircuitError("circuit.schema must be 1")
    raw_rails = source["rails"]
    if not isinstance(raw_rails, dict) or not 1 <= len(raw_rails) <= 8:
        raise CircuitError("rails must map one to eight node IDs to fixed voltages")
    rails = {_id(key, "rails key"): number(value, f"rails.{key}") for key, value in raw_rails.items()}
    resistors = _parse_resistors(source["resistors"])
    nodes = set(rails)
    for resistor in resistors:
        nodes.update((resistor.a, resistor.b))
    if len(nodes) > 24:
        raise CircuitError("the circuit has more than 24 nodes")
    lesson = _description(source["lesson"], "lesson") if "lesson" in source else None
    return Circuit(
        _description(source["title"], "title"), rails, resistors, _parse_probes(source["probes"], nodes),
        _parse_hypotheses(source["hypotheses"], {item.id for item in resistors}),
        _parse_meter(source["meter"]), lesson,
    )


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CircuitError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _reject_constant(value):
    raise CircuitError(f"invalid JSON number {value}")


def from_json(text):
    return parse(json.loads(text, parse_float=Decimal, object_pairs_hook=_unique_keys, parse_constant=_reject_constant))


def load(path):
    return from_json(Path(path).read_text(encoding="utf-8-sig"))
