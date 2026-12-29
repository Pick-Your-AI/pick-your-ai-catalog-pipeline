"""Offline adapters for explicitly permitted synthetic utility observations.

This module does not fetch, convert, approve, or publish observations.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Mapping


class UtilityDataError(ValueError):
    """An observation is malformed, ambiguous, or lacks permission."""


TARIFF_FIELDS = frozenset({"region", "currency", "unit", "effective_start", "effective_end", "rate"})
QUOTE_FIELDS = frozenset({"date", "base", "quote", "direction", "rate"})
USES = frozenset({"synthetic_fixture", "comparison"})
_UNIT = re.compile(r"(?:(?P<currency>[A-Z]{3})/)?(?P<unit>kWh|MWh|GWh|Wh|therm|MJ|GJ)\Z")


def _date(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise UtilityDataError(f"{name} must be an ISO date string")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise UtilityDataError(f"invalid {name}") from exc
    if parsed.isoformat() != value:
        raise UtilityDataError(f"{name} must use YYYY-MM-DD")
    return value


def _rate(value: Any) -> str:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise UtilityDataError("rate must be a finite decimal") from exc
    if not number.is_finite() or number < 0:
        raise UtilityDataError("rate must be a finite non-negative decimal")
    return str(number)


def _authorize(record: Mapping[str, Any], fields: frozenset[str], use: str) -> None:
    if not isinstance(record, Mapping):
        raise UtilityDataError("observation must be a mapping")
    if record.get("synthetic") is not True or use not in USES:
        raise UtilityDataError("only explicitly synthetic fixtures are accepted")
    permissions = record.get("permissions")
    if not isinstance(permissions, Mapping):
        raise UtilityDataError("field permissions are required")
    for field in fields:
        grant = permissions.get(field)
        if not isinstance(grant, (list, tuple, set, frozenset)) or use not in grant:
            raise UtilityDataError(f"missing synthetic permission for {field} and {use}")


def validate_tariff(record: Mapping[str, Any], *, use: str = "synthetic_fixture") -> dict[str, Any]:
    """Validate and return a tariff, preserving its distinct dimensions."""
    _authorize(record, TARIFF_FIELDS, use)
    if not TARIFF_FIELDS.issubset(record):
        raise UtilityDataError("tariff fields are incomplete")
    out = {k: record[k] for k in TARIFF_FIELDS}
    if any(not isinstance(out[k], str) or not out[k].strip() for k in ("region", "currency", "unit")):
        raise UtilityDataError("region, currency, and unit must be explicit non-empty strings")
    if not re.fullmatch(r"[A-Z]{3}", out["currency"]):
        raise UtilityDataError("currency must be an explicit three-letter code")
    start = _date(out["effective_start"], "effective_start")
    end = out["effective_end"]
    if end is not None:
        end = _date(end, "effective_end")
        if end < start:
            raise UtilityDataError("effective_end precedes effective_start")
    match = _UNIT.fullmatch(out["unit"])
    if match is None or (match.group("currency") and match.group("currency") != out["currency"]):
        raise UtilityDataError("unit must use an explicit supported unit and matching currency")
    out["rate"] = _rate(out["rate"])
    out["effective_start"], out["effective_end"] = start, end
    return out


def validate_quote(record: Mapping[str, Any], *, use: str = "synthetic_fixture") -> dict[str, Any]:
    """Validate a dated currency quote without changing its stated direction."""
    _authorize(record, QUOTE_FIELDS, use)
    if not QUOTE_FIELDS.issubset(record):
        raise UtilityDataError("quote fields are incomplete")
    out = {k: record[k] for k in QUOTE_FIELDS}
    out["date"] = _date(out["date"], "date")
    if any(not isinstance(out[k], str) or re.fullmatch(r"[A-Z]{3}", out[k]) is None for k in ("base", "quote")) or out["base"] == out["quote"]:
        raise UtilityDataError("base and quote must be distinct three-letter currency codes")
    if out["direction"] not in ("base_to_quote", "quote_to_base"):
        raise UtilityDataError("direction must explicitly be base_to_quote or quote_to_base")
    out["rate"] = _rate(out["rate"])
    return out


def compare_observation(current: Mapping[str, Any], prior: Mapping[str, Any] | None, *, check_date: str, kind: str = "tariff") -> dict[str, Any]:
    """Return a check receipt or review proposal; never mutate supplied records."""
    checked = _date(check_date, "check_date")
    validator = validate_tariff if kind == "tariff" else validate_quote if kind == "quote" else None
    if validator is None:
        raise UtilityDataError("kind must be tariff or quote")
    current_value = validator(current, use="comparison")
    if prior is None:
        return {"status": "review_proposal", "proposal": {"observation": deepcopy(current_value)}, "source_dates": [_source_dates(current_value, kind)]}
    prior_value = validator(prior, use="comparison")
    if current_value == prior_value:
        return {"status": "unchanged", "check_date": checked}
    return {"status": "review_proposal", "proposal": {"observation": deepcopy(current_value)},
            "source_dates": [_source_dates(current_value, kind), _source_dates(prior_value, kind)]}


def _source_dates(value: Mapping[str, Any], kind: str) -> dict[str, Any]:
    return ({"effective_start": value["effective_start"], "effective_end": value["effective_end"]}
            if kind == "tariff" else {"date": value["date"]})
