"""Offline, synthetic-only CP-09.01 price-fact normalization draft.

This module does not fetch prices, convert currency, choose a default region,
grant source rights or publish a quote. It loads route-conditioned price facts,
selects at most one rate for an exact request, and builds a quote in which an
unknown price or quantity stays unknown. A missing price is never zero.

Money is exact: decimal strings in, decimal strings out. No float is used. A
result that is not exactly representable is unknown, because no invoice
rounding policy is accepted (research #39).
"""
from __future__ import annotations

import copy
from datetime import datetime
from decimal import Context, Decimal, DecimalException, DivisionByZero, Inexact, InvalidOperation, ROUND_CEILING, localcontext
from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Any, Iterable, Mapping

from jsonschema import Draft202012Validator

QUOTE_VERSION = "price-quote-draft-0.1.0"
_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schemas" / "price-fact.schema.json"
_UTC = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$(?![\s\S])")
_DECIMAL = re.compile(r"^(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,18})?$(?![\s\S])")
_METER = re.compile(r"^[a-z][a-z0-9_]{0,63}$(?![\s\S])")
_URN = re.compile(r"^urn:pya:synthetic:[a-z0-9][a-z0-9:._-]+$(?![\s\S])")
_REGION = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$(?![\s\S])")
_CURRENCY = re.compile(r"^[A-Z]{3}$(?![\s\S])")
_PRICE_TYPES = frozenset({"list", "discounted", "promotional", "contract", "estimate"})
_MAX_FACTS = 1000


class PriceFactError(ValueError):
    """Fixed diagnostics only: never embed submitted values or schema paths."""


def _exact_context() -> Context:
    ctx = Context(prec=80, Emin=-200, Emax=200)
    ctx.traps[Inexact] = True
    ctx.traps[InvalidOperation] = True
    return ctx


def _dec(value: str) -> Decimal:
    if type(value) is not str or not _DECIMAL.fullmatch(value):
        raise PriceFactError("decimal string required")
    return Decimal(value)


def _text(value: Decimal) -> str:
    """Plain decimal text without exponent; trailing zeros removed."""
    if value == 0:
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _instant(value: Any) -> datetime:
    if type(value) is not str or not _UTC.fullmatch(value):
        raise PriceFactError("explicit UTC Z instant required")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise PriceFactError("invalid calendar instant") from None


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _check_json_shape(value: Any) -> bool:
    """Enforce exact JSON scalar/container types and bounded int/text sizes before jsonschema."""
    stack = [(value, 0)]
    nodes = text_bytes = 0
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if nodes > 10_000 or depth > 32:
            return False
        kind = type(item)
        if kind is dict:
            if nodes + len(stack) + len(item) * 2 > 10_000:
                return False
            for key, child in item.items():
                if type(key) is not str:
                    return False
                stack.append((key, depth + 1))
                stack.append((child, depth + 1))
        elif kind is list:
            if nodes + len(stack) + len(item) > 10_000:
                return False
            for child in item:
                stack.append((child, depth + 1))
        elif kind is str:
            if len(item) > 1_048_576:
                return False
            try:
                text_bytes += len(item.encode("utf-8", errors="strict"))
            except UnicodeEncodeError:
                return False
            if text_bytes > 1_048_576:
                return False
        elif kind is int:
            if item.bit_length() > 4096:
                return False
        elif kind is not bool and item is not None:
            return False
    return True


def _validate_single_fact(fact: Any, validator: Draft202012Validator) -> None:
    if type(fact) is not dict or not _check_json_shape(fact) or not validator.is_valid(fact):
        raise PriceFactError("invalid synthetic price fact")
    valid_from = _instant(fact["valid_from"])
    _instant(fact["accessed_at"])
    if fact["valid_until"] is not None and _instant(fact["valid_until"]) <= valid_from:
        raise PriceFactError("validity interval is empty")
    conditions = fact["conditions"]
    window = conditions.get("time_window")
    if window is not None and window["from_utc_hour"] >= window["until_utc_hour"]:
        raise PriceFactError("time window is empty")
    tier = conditions.get("volume_tier")
    if tier is not None and tier["max_quantity"] is not None and \
            _dec(tier["max_quantity"]) <= _dec(tier["min_quantity"]):
        raise PriceFactError("volume tier is empty")
    length = conditions.get("prompt_length_tokens")
    if length is not None and length["max_tokens"] is not None and \
            length["max_tokens"] <= length["min_tokens"]:
        raise PriceFactError("prompt length band is empty")


def load_price_facts(facts: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Validate a synthetic price-fact set. Fail closed on the first defect."""
    if type(facts) is not list or len(facts) > _MAX_FACTS:
        raise PriceFactError("price facts must be a bounded list")
    validator = _validator()
    loaded: dict[str, dict] = {}
    for fact in facts:
        _validate_single_fact(fact, validator)
        fact_id = fact["price_fact_id"]
        if fact_id in loaded:
            raise PriceFactError("duplicate price fact identity")
        loaded[fact_id] = copy.deepcopy(fact)  # later caller edits cannot reach it
    for fact in loaded.values():
        base_id = fact.get("base_price_fact_ref")
        if base_id is None:
            continue
        base = loaded.get(base_id)
        if base is None or base_id == fact["price_fact_id"]:
            raise PriceFactError("discount base rate is missing")
        matching_scope = all(
            base[key] == fact[key]
            for key in ("provider_id", "route_id", "region", "currency", "interval")
        )
        matching_meter = all(
            base["meter"][key] == fact["meter"][key]
            for key in ("meter_id", "billable_class")
        )
        if base["price_type"] != "list" or not matching_scope or not matching_meter:
            raise PriceFactError("discount base rate is not the matching list rate")
    return list(loaded.values())


def canonical_unit_price(fact: Mapping[str, Any]) -> dict:
    """Price per one meter unit, with the published factor kept beside it.

    Validates that ``fact`` conforms to the synthetic price-fact contract.
    The published price and unit text are never rewritten. A conversion that
    is not exact is unknown rather than rounded.
    """
    _validate_single_fact(fact, _validator())
    try:
        with localcontext(_exact_context()):
            amount = _dec(fact["unit_price"]) / _dec(fact["unit_quantity"])
    except (Inexact, InvalidOperation, DivisionByZero):
        return {"state": "unknown", "reason": "inexact_conversion"}
    return {"state": "known", "amount_per_meter_unit": _text(amount),
            "divided_by_unit_quantity": fact["unit_quantity"],
            "published": dict(fact["published"])}


def _undecidable(fact: Mapping[str, Any], request: Mapping[str, Any]) -> str | None:
    conditions = fact["conditions"]
    if conditions.get("unparsed"):
        return "unparsed_condition"
    tier = conditions.get("volume_tier")
    if tier is not None:
        if tier["tier_basis"] != "all_units":
            return "marginal_tier_not_priced"
        if request.get("quantity") is None:
            return "quantity_needed_for_tier"
    if conditions.get("prompt_length_tokens") is not None and request.get("prompt_tokens") is None:
        return "prompt_length_needed"
    return None


def _in_force(fact: Mapping[str, Any], at: datetime) -> bool:
    """Validity dates and time-of-day window, checked before other conditions."""
    if _instant(fact["valid_from"]) > at:
        return False
    if fact["valid_until"] is not None and _instant(fact["valid_until"]) <= at:
        return False
    window = fact["conditions"].get("time_window")
    return window is None or window["from_utc_hour"] <= at.hour < window["until_utc_hour"]


def _matches(fact: Mapping[str, Any], request: Mapping[str, Any]) -> bool:
    conditions = fact["conditions"]
    tier = conditions.get("volume_tier")
    if tier is not None:
        quantity = _dec(request["quantity"])
        if quantity < _dec(tier["min_quantity"]):
            return False
        if tier["max_quantity"] is not None and quantity >= _dec(tier["max_quantity"]):
            return False
    length = conditions.get("prompt_length_tokens")
    if length is not None:
        tokens = request["prompt_tokens"]
        if tokens < length["min_tokens"]:
            return False
        if length["max_tokens"] is not None and tokens >= length["max_tokens"]:
            return False
    return True


def _check_request(request: Mapping[str, Any]) -> datetime:
    if type(request) is not dict:
        raise PriceFactError("request must be an object")
    for key, pattern in (("route_id", _URN), ("region", _REGION), ("currency", _CURRENCY)):
        if type(request.get(key)) is not str or not pattern.fullmatch(request[key]):
            raise PriceFactError("request route, region and currency are required")
    at = _instant(request.get("at"))
    prompt = request.get("prompt_tokens")
    if prompt is not None and (type(prompt) is not int or prompt < 0):
        raise PriceFactError("prompt tokens must be a non-negative integer")
    types = request.get("price_types", ["list"])
    if type(types) is not list or not types or \
            any(type(t) is not str or t not in _PRICE_TYPES for t in types):
        raise PriceFactError("price types are invalid")
    return at


def _select_rate_validated(facts: list[dict], request: Mapping[str, Any]) -> dict:
    at = _check_request(request)
    meter_id = request.get("meter_id")
    if type(meter_id) is not str or not _METER.fullmatch(meter_id):
        raise PriceFactError("request meter is required")
    if request.get("quantity") is not None:
        _dec(request["quantity"])
    types = request.get("price_types", ["list"])
    region_unknown = False
    undecided: list[tuple[str, str]] = []
    matched: list[dict] = []
    for fact in facts:
        if fact["route_id"] != request["route_id"] or fact["meter"]["meter_id"] != meter_id \
                or fact["currency"] != request["currency"] or fact["price_type"] not in types:
            continue
        if not _in_force(fact, at):
            continue
        if type(fact["region"]) is not str:
            region_unknown = True
            continue
        if fact["region"] != request["region"]:
            continue
        reason = _undecidable(fact, request)
        if reason is not None:
            undecided.append((fact["price_fact_id"], reason))
        elif _matches(fact, request):
            matched.append(fact)
    if undecided:
        return {"state": "unknown", "reason": sorted({r for _, r in undecided})[0],
                "candidates": sorted({i for i, _ in undecided} | {f["price_fact_id"] for f in matched})}
    if len(matched) > 1:
        return {"state": "unknown", "reason": "ambiguous_rate",
                "candidates": sorted(f["price_fact_id"] for f in matched)}
    if not matched:
        return {"state": "unknown",
                "reason": "region_unknown" if region_unknown else "no_matching_rate",
                "candidates": []}
    fact = matched[0]
    return {"state": "known", "price_fact_id": fact["price_fact_id"],
            "price_type": fact["price_type"], "unit_price": fact["unit_price"],
            "unit_quantity": fact["unit_quantity"], "interval": fact["interval"],
            "billable_class": fact["meter"]["billable_class"],
            "billing_rules": copy.deepcopy(fact["billing_rules"]),
            "evidence": dict(fact["evidence"]),
            "source_use_decision_ref": fact["source_use_decision_ref"]}


def select_rate(facts: list[dict], request: Mapping[str, Any]) -> dict:
    """Return the one rate that applies to an exact request, or unknown.

    Validates ``facts`` at the boundary so only synthetic, schema-compliant
    facts can be selected. There is no region, currency, route or time
    fallback. A fact with an unknown region never matches. List rates are
    the default; a discount is used only when the request asks for it. If any
    candidate cannot be decided, the answer is unknown, because it could also
    apply.
    """
    validated_facts = load_price_facts(facts)
    return _select_rate_validated(validated_facts, request)


def _billable(requested: Decimal, rules: Mapping[str, Any]) -> tuple[Decimal, list[str]]:
    """Requested usage becomes billable usage. Increments, then minimums."""
    notes: list[str] = []
    billable = requested
    rounding = rules["rounding"]
    if rounding["state"] == "evidenced":
        step = _dec(rounding["increment"])
        with localcontext(_exact_context()) as ctx:
            ctx.traps[Inexact] = False
            billable = (requested / step).to_integral_value(rounding=ROUND_CEILING) * step
    else:
        notes.append("rounding_not_evidenced")
    minimum = rules["minimum_billable_quantity"]
    if minimum["state"] == "evidenced":
        if requested > 0:
            billable = max(billable, _dec(minimum["quantity"]))
    else:
        notes.append("minimum_not_evidenced")
    allowance_state = rules["included_allowance"]["state"]
    if allowance_state == "evidenced":
        # Research #39 applies allowances once across their full scope.
        notes.append("allowance_not_applied")
    elif allowance_state == "not_evidenced":
        notes.append("allowance_not_evidenced")
    return billable, notes


def quote(facts: list[dict], request: Mapping[str, Any]) -> dict:
    """Build a synthetic quote. Never a complete-cost claim with an unknown.

    Validates ``facts`` at the boundary so only synthetic, schema-compliant
    facts can be priced. ``request`` names the route, region, currency, instant,
    every meter the build requires (for example tokens, storage, egress and
    retries) and the requested quantity per meter. A total is given only when
    every required meter has a known rate, billing interval and quantity, an
    exact amount, and evidenced billing rules. Otherwise the sum of the known
    lines is labelled partial, and the unknown meters are listed.

    A known line carries the selected rate's ``unit_price``, ``unit_quantity``,
    ``interval`` and ``billable_class`` beside the computed amount, so the line
    stays traceable to the fact it prices.

    ``request["price_types"]`` is passed to ``select_rate`` for every meter;
    when it is absent only list rates are used. If the sum of exact line
    amounts is not exact, the quote fails closed with ``PriceFactError``.
    """
    validated_facts = load_price_facts(facts)
    _check_request(request)
    required = request.get("required_meters")
    if type(required) is not list or not required or len(required) > 64 or \
            any(type(m) is not str or not _METER.fullmatch(m) for m in required) or \
            len(set(required)) != len(required):
        raise PriceFactError("required meters must be a unique non-empty list")
    usage = request.get("usage", {})
    if type(usage) is not dict or any(type(k) is not str or k not in required for k in usage):
        raise PriceFactError("usage names a meter that is not required")
    lines = []
    known_sum: Decimal | None = None
    refs: list[Any] = []
    for meter_id in required:
        line: dict[str, Any] = {"meter_id": meter_id}
        quantity = usage.get(meter_id)
        if quantity is None:
            line.update(state="unknown", reason="quantity_unknown", amount=None)
            lines.append(line)
            continue
        requested = _dec(quantity)
        rate = _select_rate_validated(validated_facts, {**request, "meter_id": meter_id, "quantity": quantity})
        if rate["state"] != "known":
            line.update(state="unknown", reason=rate["reason"], amount=None,
                        requested_quantity=quantity)
            lines.append(line)
            continue
        if rate["interval"] == "unknown":
            line.update(state="unknown", reason="interval_unknown", amount=None,
                        requested_quantity=quantity, price_fact_id=rate["price_fact_id"])
            lines.append(line)
            continue
        billable, notes = _billable(requested, rate["billing_rules"])
        try:
            with localcontext(_exact_context()):
                amount = billable * _dec(rate["unit_price"]) / _dec(rate["unit_quantity"])
        except (Inexact, InvalidOperation, DivisionByZero):
            line.update(state="unknown", reason="inexact_amount", amount=None,
                        requested_quantity=quantity, price_fact_id=rate["price_fact_id"])
            lines.append(line)
            continue
        refs.append(rate["source_use_decision_ref"])
        line.update(state="known", amount=_text(amount), requested_quantity=quantity,
                    billable_quantity=_text(billable), price_fact_id=rate["price_fact_id"],
                    price_type=rate["price_type"], unit_price=rate["unit_price"],
                    unit_quantity=rate["unit_quantity"], interval=rate["interval"],
                    billable_class=rate["billable_class"], evidence=rate["evidence"],
                    source_use_decision_ref=rate["source_use_decision_ref"],
                    qualifications=notes)
        try:
            with localcontext(_exact_context()):
                known_sum = amount if known_sum is None else known_sum + amount
        except DecimalException:
            raise PriceFactError("quote subtotal is not exact") from None
        lines.append(line)
    unknown = [ln["meter_id"] for ln in lines if ln["state"] != "known"]
    qualified = [ln["meter_id"] for ln in lines if ln["state"] == "known" and ln["qualifications"]]
    complete = not unknown and not qualified
    rights = "unknown" if unknown or any(r is None for r in refs) else "synthetic_decision_referenced"
    return {
        "schema_version": QUOTE_VERSION, "synthetic": True, "publication_eligible": False,
        "rights_cleared": False, "currency": request["currency"], "region": request["region"],
        "route_id": request["route_id"], "at": request["at"], "lines": lines,
        "complete_cost_claim": complete,
        "total": _text(known_sum) if complete and known_sum is not None else None,
        "known_subtotal": None if known_sum is None else
        {"amount": _text(known_sum), "partial": not complete},
        "unknown_meters": unknown, "qualified_meters": qualified, "rights_status": rights,
    }


__all__ = ["PriceFactError", "QUOTE_VERSION", "canonical_unit_price", "load_price_facts",
           "quote", "select_rate"]
