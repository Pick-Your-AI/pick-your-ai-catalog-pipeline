"""Offline synthetic manual intake for invented shop offers.

This module creates review proposals only. It neither retrieves nor approves
offers, and its synthetic permissions are not production rights decisions.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

FIELDS = ("merchant_id", "offer_id", "currency", "amount", "tax_treatment",
          "stock_state", "source_date", "effective_date")
TAX = {"inclusive", "exclusive", "unknown"}
STOCK = {"in_stock", "out_of_stock", "preorder", "unknown"}


class IntakeError(ValueError):
    """Fixed validation or permission error; input values are never included."""


@dataclass(frozen=True)
class Permission:
    field: str
    intended_use: str
    allowed: bool
    synthetic: bool


def _date(value, field):
    if value is None:
        return {"status": "unknown", "reason": "not_supplied"}
    if type(value) is not str:
        raise IntakeError("invalid_" + field)
    try:
        date.fromisoformat(value)
    except ValueError:
        raise IntakeError("invalid_" + field) from None
    return value


def normalize_offer(offer, permissions, intended_use):
    """Validate an invented offer and explicit per-field synthetic permissions."""
    if type(offer) is not dict or not intended_use:
        raise IntakeError("invalid_request")
    if type(permissions) not in (list, tuple):
        raise IntakeError("invalid_permissions")
    perms = {}
    for p in permissions:
        if not isinstance(p, Permission) or p.field in perms:
            raise IntakeError("invalid_permissions")
        perms[p.field] = p
    for field in FIELDS:
        p = perms.get(field)
        if p is None or p.intended_use != intended_use or p.allowed is not True or p.synthetic is not True:
            raise IntakeError("permission_denied:" + field)
    if set(offer) - set(FIELDS):
        raise IntakeError("unknown_field")
    out = {}
    for field in ("merchant_id", "offer_id"):
        val = offer.get(field)
        if type(val) is not str or not val.strip():
            out[field] = {"status": "unknown", "reason": "not_supplied"}
        else:
            out[field] = val
    cur = offer.get("currency")
    if cur is None:
        out["currency"] = {"status": "unknown", "reason": "not_supplied"}
    elif type(cur) is not str or len(cur) != 3 or not cur.isalpha() or not cur.isupper():
        raise IntakeError("invalid_currency")
    else:
        out["currency"] = cur
    amt = offer.get("amount")
    if amt is None:
        out["amount"] = {"status": "unknown", "reason": "not_supplied"}
    else:
        try:
            out["amount"] = Decimal(amt) if type(amt) in (str, int) else Decimal("invalid")
        except (InvalidOperation, ValueError):
            raise IntakeError("invalid_amount") from None
        if not out["amount"].is_finite() or out["amount"] < 0:
            raise IntakeError("invalid_amount")
    tax = offer.get("tax_treatment")
    if tax is None: tax = {"status": "unknown", "reason": "not_supplied"}
    if tax != {"status": "unknown", "reason": "not_supplied"} and tax not in TAX: raise IntakeError("invalid_tax_treatment")
    out["tax_treatment"] = tax
    stock = offer.get("stock_state")
    if stock is None: stock = {"status": "unknown", "reason": "not_supplied"}
    if stock != {"status": "unknown", "reason": "not_supplied"} and stock not in STOCK: raise IntakeError("invalid_stock_state")
    out["stock_state"] = stock
    out["source_date"] = _date(offer.get("source_date"), "source_date")
    out["effective_date"] = _date(offer.get("effective_date"), "effective_date")
    return out


def compare_observation(current, previous, checked_on, approved):
    """Return a check-only result or proposal; never mutate approved data."""
    _date(checked_on, "checked_on")
    if previous is not None and current == previous:
        return {"status": "unchanged", "checked_on": checked_on, "approved": approved}
    return {"status": "review_proposal", "proposed": current,
            "approved": approved, "checked_on": checked_on}
