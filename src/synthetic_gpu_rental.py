"""Offline comparison of explicitly synthetic GPU rental offers.

This adapter consumes caller-supplied fixtures only. It performs no acquisition,
normalization, currency conversion, publication, or permission grant. Permission
decisions are synthetic fixture assertions and never authorize real data.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping, Sequence


class RentalError(ValueError):
    """Fixed diagnostic for invalid, unpermitted, or ambiguous fixture input."""


_FIELDS = (
    "offer_id", "source_id", "material_id", "provider", "region", "gpu_count",
    "billing_unit", "currency", "source_date", "commitment", "price", "synthetic",
)
_TEXT_FIELDS = tuple(k for k in _FIELDS if k not in ("gpu_count", "synthetic"))
_COMPARE_FIELDS = ("provider", "region", "gpu_count", "billing_unit", "currency", "commitment")
_PERMITTED_FIELDS = _FIELDS[:-1]


def _check_date(value: Any) -> str:
    if type(value) is not str:
        raise RentalError("invalid_check_date")
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError:
        raise RentalError("invalid_check_date") from None
    return value


def _validate_offer(offer: Any) -> dict:
    if type(offer) is not dict or set(offer) != set(_FIELDS):
        raise RentalError("invalid_offer_shape")
    for field in _TEXT_FIELDS:
        if type(offer[field]) is not str or not offer[field].strip():
            raise RentalError("invalid_offer_field")
    if type(offer["gpu_count"]) is not int or offer["gpu_count"] <= 0:
        raise RentalError("invalid_offer_field")
    if offer["synthetic"] is not True:
        raise RentalError("real_offer_not_authorized")
    _check_date(offer["source_date"])
    price = offer["price"]
    if type(price) is not str:
        raise RentalError("invalid_offer_field")
    try:
        amount = Decimal(price)
    except InvalidOperation:
        raise RentalError("invalid_offer_field") from None
    if not amount.is_finite() or amount < 0:
        raise RentalError("invalid_offer_field")
    return dict(offer)


def _authorize(offer: Mapping[str, Any], decide: Callable, product_id: str) -> None:
    if not callable(decide):
        raise RentalError("permission_denied")
    for field in _PERMITTED_FIELDS:
        request = {
            "product_id": product_id, "operation": "internal_research",
            "as_of": offer["source_date"], "production": False, "synthetic": True,
            "fields": [{"path": field, "sources": [{
                "source_id": offer["source_id"], "material_id": offer["material_id"],
            }]}],
        }
        try:
            decision = decide(request)
        except Exception:
            raise RentalError("permission_denied") from None
        if getattr(decision, "allowed", None) is not True:
            raise RentalError("permission_denied")


def _terms(offer: Mapping[str, Any]) -> tuple:
    return tuple(offer[field] for field in _COMPARE_FIELDS)


def compare_offers(
    primary_offers: Sequence[Mapping[str, Any]],
    comparison_offers: Sequence[Mapping[str, Any]],
    *,
    check_date: str,
    decide: Callable,
    product_id: str = "synthetic:gpu-rental",
) -> dict:
    """Compare synthetic offers with identical terms and field-level permission.

    Matching requires the declared commercial terms to agree exactly. Every
    input field is individually checked against its source permission decision.
    The returned changed rows are proposals for human review only.
    """
    checked_date = _check_date(check_date)
    if type(product_id) is not str or not product_id.strip():
        raise RentalError("invalid_product_id")
    if not product_id.startswith("synthetic:"):
        raise RentalError("real_product_not_authorized")
    if type(primary_offers) not in (list, tuple) or type(comparison_offers) not in (list, tuple):
        raise RentalError("invalid_offer_collection")
    primary = [_validate_offer(o) for o in primary_offers]
    comparison = [_validate_offer(o) for o in comparison_offers]
    for offer in primary + comparison:
        _authorize(offer, decide, product_id)
    p_counts: dict[tuple, int] = {}
    c_counts: dict[tuple, int] = {}
    for offer in primary:
        p_counts[_terms(offer)] = p_counts.get(_terms(offer), 0) + 1
    for offer in comparison:
        c_counts[_terms(offer)] = c_counts.get(_terms(offer), 0) + 1

    rows = []
    used = set()
    for p in primary:
        candidates = [(i, c) for i, c in enumerate(comparison) if _terms(p) == _terms(c)]
        ambiguous = p_counts[_terms(p)] != 1 or c_counts.get(_terms(p), 0) > 1
        if len(candidates) != 1 or ambiguous:
            rows.append({"status": "ambiguous" if len(candidates) > 1 or ambiguous else "unmatched",
                         "primary": p, "comparison": [c for _, c in candidates]})
            continue
        i, c = candidates[0]
        used.add(i)
        same = Decimal(p["price"]) == Decimal(c["price"])
        rows.append({"status": "unchanged" if same else "changed", "primary": p,
                     "comparison": c, "check_date": checked_date,
                     "proposal": None if same else {"synthetic": True,
                         "requires_human_review": True, "offers": [dict(p), dict(c)]}})
    for i, c in enumerate(comparison):
        if i not in used and not any(_terms(p) == _terms(c) for p in primary):
            rows.append({"status": "unmatched", "comparison": c})
    return {"synthetic": True, "publication_eligible": False, "check_date": checked_date,
            "rows": rows}
