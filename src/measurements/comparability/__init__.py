"""Offline, synthetic-only CP-09.04 comparison eligibility draft.

This module decides whether two synthetic measurements may be compared. It
fetches nothing, reads no real benchmark, grants no source right and
publishes nothing. It fails closed: a missing or unknown condition gives
"insufficient_evidence", an unknown or denied display right gives
"withheld", and a different condition gives "incompatible". An absent
measurement is never shown as a bad result. An order is stated only when
both measurements are compatible, independently reviewed and their
uncertainty intervals do not overlap. Otherwise a tie or no order is kept.

Contributor leaderboard concepts are out of scope here and are refused.
The synthetic "independently_reviewed" label is a fixture state, not a
review receipt, and it never satisfies a real gate.
"""
from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from jsonschema import Draft202012Validator

ELIGIBILITY_VERSION = "comparison-eligibility-draft-0.1.0"
_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schemas" / "comparison-eligibility.schema.json"
_MAX_SET = 50
# Each field must be present and equal for its dimension to qualify.
_DIMENSIONS = {
    "task": ("task_id",),
    "dataset": ("dataset_id", "dataset_version"),
    "hardware": ("hardware_id",),
    "precision": ("precision",),
    "workload": ("workload_id",),
    "metric": ("metric_id",),
    "unit": ("unit",),
    "measurement_scope": ("measurement_scope",),
    "direction": ("direction",),
}
_PRECEDENCE = ("withheld", "incompatible", "insufficient_evidence")


class ComparabilityError(ValueError):
    """Fixed diagnostics only: never embed submitted values or schema paths."""


def _schema() -> dict:
    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return schema


def _measurement_validator() -> Draft202012Validator:
    schema = _schema()
    return Draft202012Validator({"$schema": schema["$schema"], "$defs": schema["$defs"],
                                 "$ref": "#/$defs/measurement"})


def _check(item: Any, validator: Draft202012Validator) -> dict:
    if type(item) is not dict or not validator.is_valid(item):
        raise ComparabilityError("invalid synthetic measurement")
    if item["state"] == "measured" and Decimal(item["low"]) > Decimal(item["high"]):
        raise ComparabilityError("measurement interval is inverted")
    return item


def _known(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str) and value.lower() == "unknown":
        return False
    return True


def _reasons(a: Mapping, b: Mapping) -> dict[str, set]:
    found: dict[str, set] = {"withheld": set(), "incompatible": set(), "insufficient_evidence": set()}
    for item in (a, b):
        if item["ranking_scope"] != "model_benchmark":
            found["incompatible"].add("scope:not_model_benchmark")
        if item["display_use"] != "permitted":
            found["withheld"].add("source_use:" + item["display_use"])
        if item["state"] != "measured":
            found["insufficient_evidence"].add("measurement:absent")
        if item["review"] != "independently_reviewed":
            found["insufficient_evidence"].add("review:not_independent")
        if item["evidence_label"] == "estimate":
            # Estimate is a non-measured grade: it is never ordered.
            found["insufficient_evidence"].add("evidence_label:estimate")
    if a["state"] != "measured" or b["state"] != "measured":
        # An absent measurement is never a negative result: no condition of
        # it is compared, so it cannot make the pair incompatible.
        return found
    for name, fields in _DIMENSIONS.items():
        for field in fields:
            first, second = a[field], b[field]
            if not _known(first) or not _known(second):
                found["insufficient_evidence"].add(name + ":unknown")
            elif first != second:
                found["incompatible"].add(name + ":differs")
    if a["evidence_label"] != b["evidence_label"]:
        found["incompatible"].add("evidence_label:differs")
    for item in (a, b):
        if item["n_runs"] is None or item["n_runs"] < 2:
            found["insufficient_evidence"].add("statistic:insufficient_runs")
        if item["confidence_level"] is None:
            found["insufficient_evidence"].add("statistic:no_confidence_level")
    a_confidence, b_confidence = a["confidence_level"], b["confidence_level"]
    if (a_confidence is not None and b_confidence is not None
            and Decimal(a_confidence) != Decimal(b_confidence)):
        found["incompatible"].add("statistic:differs")
    return found


def _subject(item: Mapping, withheld: bool) -> dict:
    if withheld:
        # Nothing derived from a withheld measurement is shown, only its id.
        return {"measurement_id": item["measurement_id"], "evidence_label": None, "review": None,
                "state": None, "low": None, "high": None, "confidence_level": None,
                "excluded_configurations": None}
    shown = item["state"] == "measured"
    return {"measurement_id": item["measurement_id"], "evidence_label": item["evidence_label"],
            "review": item["review"], "state": item["state"],
            "low": item["low"] if shown else None, "high": item["high"] if shown else None,
            "confidence_level": item["confidence_level"] if shown else None,
            "excluded_configurations": sorted(item["excluded_configurations"])}


def _relation(a: Mapping, b: Mapping) -> str:
    a_low, a_high, b_low, b_high = (Decimal(a["low"]), Decimal(a["high"]),
                                    Decimal(b["low"]), Decimal(b["high"]))
    lower_is_better = a["direction"] == "lower_is_better"
    if a_low > b_high:
        return "second_better" if lower_is_better else "first_better"
    if b_low > a_high:
        return "first_better" if lower_is_better else "second_better"
    return "indistinguishable"


def compare(first: Mapping[str, Any], second: Mapping[str, Any], comparison_id: str) -> dict:
    """Return the eligibility result for two synthetic measurements."""
    validator = _measurement_validator()
    a, b = _check(first, validator), _check(second, validator)
    if a["measurement_id"] == b["measurement_id"]:
        raise ComparabilityError("a measurement cannot be compared with itself")
    found = _reasons(a, b)
    verdict = next((v for v in _PRECEDENCE if found[v]), "compatible")
    # Keep every reason, in a fixed order, so a consumer sees all of them.
    # Under withheld, only the source-use reasons are shown: other reasons
    # are derived from the withheld measurement.
    if verdict == "withheld":
        reasons = sorted(found["withheld"])
    else:
        reasons = sorted(set().union(*found.values())) if verdict != "compatible" else []
    result = {
        "schema_version": ELIGIBILITY_VERSION, "synthetic": True, "publication_eligible": False,
        "comparison_id": comparison_id, "verdict": verdict, "reasons": reasons,
        "subjects": [_subject(a, verdict == "withheld"), _subject(b, verdict == "withheld")],
        "relation": _relation(a, b) if verdict == "compatible" else "not_assessed",
    }
    if not Draft202012Validator(_schema()).is_valid(result):
        raise ComparabilityError("derived eligibility result is invalid")
    return result


def rank_set(measurements: Sequence[Mapping[str, Any]], set_id: str) -> dict:
    """Order a set only when every pair is compatible and strictly separated.

    Any incomparable pair withholds the order. Any tie gives a partial order
    with no list. No ordered list is made from overlapping intervals.
    """
    if type(measurements) is not list or not 2 <= len(measurements) <= _MAX_SET:
        raise ComparabilityError("expected two to fifty measurements")
    pairs = []
    for i in range(len(measurements)):
        for j in range(i + 1, len(measurements)):
            pairs.append(compare(measurements[i], measurements[j], f"{set_id}:pair-{i}-{j}"))
    ids = [m["measurement_id"] for m in measurements]
    if any(p["verdict"] != "compatible" for p in pairs):
        return {"ordering": "withheld", "ranked": None, "pairs": pairs}
    if any(p["relation"] == "indistinguishable" for p in pairs):
        return {"ordering": "partial", "ranked": None, "pairs": pairs}
    wins = {mid: 0 for mid in ids}
    for p in pairs:
        first, second = (s["measurement_id"] for s in p["subjects"])
        wins[first if p["relation"] == "first_better" else second] += 1
    return {"ordering": "strict", "ranked": sorted(ids, key=lambda m: -wins[m]), "pairs": pairs}
