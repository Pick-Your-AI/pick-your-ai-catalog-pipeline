"""Offline synthetic manual intake for caller-invented regional plan terms.

This adapter does not acquire source material, authenticate decisions, or approve
changes. Every input and output is explicitly synthetic and review-only.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date


class SyntheticPlanError(ValueError):
    """Invalid synthetic plan input or missing field-use permission."""


def _date(value, field, optional=False):
    if optional and value is None:
        return
    if type(value) is not str:
        raise SyntheticPlanError(f"{field}: expected ISO date")
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError as exc:
        raise SyntheticPlanError(f"{field}: expected ISO date") from exc


def _validate(observation):
    required = {"synthetic", "plan_id", "region", "currency", "source_date", "terms"}
    if type(observation) is not dict or set(observation) != required or observation["synthetic"] is not True:
        raise SyntheticPlanError("observation: invalid synthetic shape")
    for key in ("plan_id", "region", "currency"):
        if type(observation[key]) is not str or not observation[key].strip():
            raise SyntheticPlanError(f"{key}: required explicit string")
    _date(observation["source_date"], "source_date")
    terms = observation["terms"]
    if type(terms) is not dict or not terms:
        raise SyntheticPlanError("terms: expected nonempty mapping")
    for name, term in terms.items():
        if type(name) is not str or not name or type(term) is not dict:
            raise SyntheticPlanError("terms: invalid field")
        date_fields = (
            ("effective_from", "effective_from_unknown_reason"),
            ("effective_to", "effective_to_unknown_reason"),
        )
        if set(term) != {"value", "effective_from", "effective_to", "unknown_reason",
                         "effective_from_unknown_reason", "effective_to_unknown_reason"}:
            raise SyntheticPlanError(f"{name}: invalid term shape")
        for date_field, reason_field in date_fields:
            _date(term[date_field], f"{name}.{date_field}", optional=True)
            reason = term[reason_field]
            if term[date_field] is None:
                if type(reason) is not str or not reason.strip():
                    raise SyntheticPlanError(f"{name}.{date_field}: unknown date needs a reason")
            elif reason is not None:
                raise SyntheticPlanError(f"{name}.{date_field}: known date cannot have unknown reason")
        if term["effective_from"] and term["effective_to"] and term["effective_to"] < term["effective_from"]:
            raise SyntheticPlanError(f"{name}: end precedes start")
        if term["value"] is None:
            if type(term["unknown_reason"]) is not str or not term["unknown_reason"].strip():
                raise SyntheticPlanError(f"{name}: unknown fact needs a reason")
        elif term["unknown_reason"] is not None:
            raise SyntheticPlanError(f"{name}: known fact cannot have unknown reason")


def intake_plan(observation, decisions, intended_use, checked_at, previous=None):
    """Check synthetic per-term permission, then compare with caller's prior copy.

    `decisions` must contain one synthetic allow decision per field (`plan_id`, `region`, `currency`,
    `source_date`, or `terms.<name>`), scoped to `intended_use`. Missing, duplicate,
    malformed or denied decisions stop intake.
    """
    _validate(observation)
    _date(checked_at, "checked_at")
    if type(intended_use) is not str or not intended_use:
        raise SyntheticPlanError("intended_use: required")
    if previous is not None:
        _validate(previous)
    if type(decisions) is not list:
        raise SyntheticPlanError("decisions: expected list")
    by_field = {}
    for decision in decisions:
        if type(decision) is not dict or set(decision) != {"field", "intended_use", "allowed", "synthetic"}:
            raise SyntheticPlanError("decision: invalid shape")
        field = decision["field"]
        if type(field) is not str or type(decision["intended_use"]) is not str:
            raise SyntheticPlanError("decision: field and intended use must be strings")
        if field in by_field:
            raise SyntheticPlanError("decision: duplicate field")
        by_field[field] = decision
    fields = ["plan_id", "region", "currency", "source_date"] + [
        f"terms.{name}" for name in observation["terms"]]
    for field in fields:
        d = by_field.get(field)
        if not d or d["synthetic"] is not True or d["intended_use"] != intended_use or d["allowed"] is not True:
            raise SyntheticPlanError(f"{field}: missing or denied synthetic permission")
    if previous is not None and observation == previous:
        return {"synthetic": True, "status": "unchanged", "checked_at": checked_at}
    return {"synthetic": True, "status": "review_proposal", "proposal": deepcopy(observation)}
