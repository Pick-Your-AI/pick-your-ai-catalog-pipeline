"""Offline, synthetic-only CP-09.03 derived-estimate lineage draft.

An estimate here is an interval, never a point. It keeps the exact input
facts (with their versions), the formula version and the scenario, so that it
can be re-derived and checked. This module fetches no price, converts no
currency, grants no source right and publishes nothing. An unknown input
withholds the component that needs it, and any withheld component withholds
the total. No ranking is produced.

An estimate is a value. A newer source price creates a new estimate with new
inputs; it never edits an earlier one.
"""
from __future__ import annotations

from decimal import Context, Decimal, Inexact, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Mapping

from jsonschema import Draft202012Validator

ESTIMATE_VERSION = "derived-estimate-draft-0.1.0"
FORMULA_ID = "urn:pya:synthetic:formula:tco-interval"
FORMULA_VERSION = "0.1.0"
_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schemas" / "derived-estimate.schema.json"
_DECIMAL = re.compile(r"^(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,18})?$(?![\s\S])")
_SCALE = Decimal("1e-12")
_LIMIT = Decimal("1e18")
# Outward rounding is intended, so it must not trap Inexact.
_ROUND = Context(prec=120, Emin=-300, Emax=300)
_COMPONENTS = ("compute", "energy", "amortization", "labor")
# role -> (kind, unit, component that needs it)
_ROLES = {
    "compute_rate": ("rate", "currency_per_hour", "compute"),
    "utilization": ("utilization", "fraction", "energy"),
    "power_draw": ("power_measurement", "kilowatt", "energy"),
    "energy_price": ("rate", "currency_per_kilowatt_hour", "energy"),
    "amortization": ("amortization", "currency_per_hour", "amortization"),
    "labor": ("labor_assumption", "currency_per_hour", "labor"),
}


class EstimateError(ValueError):
    """Fixed diagnostics only: never embed submitted values or schema paths."""


def _validator() -> Draft202012Validator:
    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _dec(value: Any) -> Decimal:
    if type(value) is not str or not _DECIMAL.fullmatch(value):
        raise EstimateError("decimal string required")
    return Decimal(value)


def _text(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _ctx() -> Context:
    # The schema allows 36 digits per factor and 18 fractional digits at utilization <= 1.
    # A four-factor energy coefficient therefore fits in 126 digits.
    ctx = Context(prec=128, Emin=-300, Emax=300)
    ctx.traps[Inexact] = True
    ctx.traps[InvalidOperation] = True
    return ctx


def _bounds(item: Mapping[str, Any]) -> tuple[Decimal, Decimal]:
    if item["state"] == "measured":
        value = _dec(item["value"])
        return value, value
    low, high = _dec(item["low"]), _dec(item["high"])
    if low > high:
        raise EstimateError("assumed range is inverted")
    return low, high


def _digest(formula: Mapping, scenario: Mapping, inputs: list) -> str:
    """Hash input lineage only: formula, scenario and inputs, not estimate_id."""
    body = json.dumps({"formula": formula, "scenario": scenario, "inputs": inputs},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _checked_inputs(inputs: Any) -> dict[str, dict]:
    if type(inputs) is not list:
        raise EstimateError("inputs must be a list")
    by_role: dict[str, dict] = {}
    for item in inputs:
        role = item.get("role") if type(item) is dict else None
        if type(role) is not str or role not in _ROLES:
            raise EstimateError("unknown input role")
        kind, unit, _ = _ROLES[role]
        if role in by_role:
            raise EstimateError("duplicate input role")
        if item.get("kind") != kind or item.get("unit") != unit:
            raise EstimateError("input kind or unit does not match its role")
        by_role[role] = item.copy()
    if set(by_role) != set(_ROLES):
        raise EstimateError("every role needs an explicit input, even if unknown")
    return by_role


def derive_estimate(request: Mapping[str, Any]) -> dict:
    """Derive one interval estimate from explicit inputs.

    The request has estimate_id, formula, scenario and inputs, in the shapes
    of derived-estimate.schema.json. Fail closed on a malformed request.
    """
    if type(request) is not dict or set(request) != {"estimate_id", "formula", "scenario", "inputs"}:
        raise EstimateError("malformed estimate request")
    formula = request["formula"]
    if formula != {"formula_id": FORMULA_ID, "version": FORMULA_VERSION}:
        raise EstimateError("unknown formula or version")
    scenario, inputs = request["scenario"], request["inputs"]
    by_role = _checked_inputs(inputs)
    draft = {
        "schema_version": ESTIMATE_VERSION, "synthetic": True,
        "publication_eligible": False, "ranking_eligible": False,
        "estimate_id": request["estimate_id"], "formula": dict(formula),
        "scenario": scenario, "inputs": [by_role[role] for role in _ROLES],
        "components": [], "result": {}, "inputs_sha256": "0" * 64,
    }
    validator = _validator()
    # Check the request shape first by validating with placeholder outputs.
    draft["components"] = [{"component": c, "status": "missing", "low": None, "high": None}
                           for c in _COMPONENTS]
    draft["result"] = {"state": "withheld", "low": None, "high": None,
                       "qualifiers": [], "withheld_reasons": ["placeholder"]}
    if not validator.is_valid(draft):
        raise EstimateError("invalid estimate request")
    excluded = set(scenario["excluded_components"])
    draft["scenario"] = {
        **scenario,
        "excluded_components": [name for name in _COMPONENTS if name in excluded],
    }
    hours = _dec(draft["scenario"]["horizon_hours"])
    if hours == 0:
        raise EstimateError("horizon must be positive")
    for role in _ROLES:
        item = by_role[role]
        if item["state"] != "unknown":
            _, hi = _bounds(item)
            if role == "utilization" and hi > 1:
                raise EstimateError("utilization is above one")
    components, reasons, assumed = [], [], False
    low_total = high_total = Decimal(0)
    try:
        ctx = _ctx()
        for name in _COMPONENTS:
            if name in excluded:
                components.append({"component": name, "status": "excluded", "low": None, "high": None})
                continue
            needed = [by_role[r] for r, (_, _, c) in _ROLES.items() if c == name]
            if any(i["state"] == "unknown" for i in needed):
                components.append({"component": name, "status": "missing", "low": None, "high": None})
                reasons.append("missing_" + name)
                continue
            assumed = assumed or any(i["state"] == "assumed" for i in needed)
            low, high = hours, hours
            for item in needed:
                lo, hi = _bounds(item)
                if item["role"] == "utilization" and hi > 1:
                    raise EstimateError("utilization is above one")
                low, high = ctx.multiply(low, lo), ctx.multiply(high, hi)
            low = low.quantize(_SCALE, rounding=ROUND_FLOOR, context=_ROUND)
            high = high.quantize(_SCALE, rounding=ROUND_CEILING, context=_ROUND)
            if high >= _LIMIT:
                components.append({"component": name, "status": "out_of_range",
                                   "low": None, "high": None})
                reasons.append("out_of_range_" + name)
                continue
            components.append({"component": name, "status": "included",
                               "low": _text(low), "high": _text(high)})
            low_total, high_total = ctx.add(low_total, low), ctx.add(high_total, high)
    except (Inexact, InvalidOperation):
        raise EstimateError("estimate is not exactly representable") from None
    if not reasons and len(excluded) == len(_COMPONENTS):
        reasons.append("no_component_in_scope")
    if not reasons and high_total >= _LIMIT:
        reasons.append("result_out_of_range")
    if reasons:
        result = {"state": "withheld", "low": None, "high": None,
                  "qualifiers": [], "withheld_reasons": sorted(reasons)}
    else:
        qualifiers = ["range_not_point"]
        if assumed:
            qualifiers.append("assumed_inputs")
        if excluded:
            qualifiers.append("excluded_components")
        result = {"state": "bounded", "low": _text(low_total), "high": _text(high_total),
                  "qualifiers": sorted(qualifiers), "withheld_reasons": []}
    draft["components"], draft["result"] = components, result
    draft["inputs_sha256"] = _digest(draft["formula"], draft["scenario"], draft["inputs"])
    if not validator.is_valid(draft):
        raise EstimateError("derived estimate is invalid")
    return draft



def verify_estimate(estimate: Mapping[str, Any]) -> bool:
    """Re-derive an estimate from its own recorded inputs and compare.

    True means the stored lineage reproduces the stored result under this
    formula version. It does not mean the inputs are true, current, rights
    cleared or independently reviewed.
    """
    if type(estimate) is not dict or not _validator().is_valid(estimate):
        return False
    try:
        again = derive_estimate({k: estimate[k] for k in ("estimate_id", "formula", "scenario", "inputs")})
    except EstimateError:
        return False
    # Earlier draft receipts hashed inputs and exclusions in the stored order.
    again["inputs"] = estimate["inputs"]
    again["scenario"] = estimate["scenario"]
    again["inputs_sha256"] = _digest(again["formula"], again["scenario"], again["inputs"])
    return again == estimate


def differs_from_current(estimate: Mapping[str, Any], current_inputs: list) -> bool:
    """Tell whether newer inputs differ from a pinned estimate's inputs.

    It only reports. It never edits the estimate: a pinned estimate stays as
    derived, and a changed input needs a new estimate with a new identity.
    """
    try:
        by_role = _checked_inputs(list(current_inputs))
        ordered = [by_role[item["role"]] for item in estimate["inputs"]]
    except (EstimateError, KeyError, TypeError):
        return True
    digest = _digest(estimate["formula"], estimate["scenario"], ordered)
    return digest != estimate["inputs_sha256"]
