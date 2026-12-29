"""Offline synthetic manual hardware intake and comparison.

Caller supplied observations only; this module does not fetch, approve or publish.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date
import math


class HardwareIntakeError(ValueError):
    """Fixed, non-sensitive intake failure."""


_FIELDS = frozenset({"memory_capacity", "memory_transfer_rate"})
_UNITS = {"memory_capacity": frozenset({"GB", "TB"}),
          "memory_transfer_rate": frozenset({"MT/s", "MHz"})}


def _day(value):
    if type(value) is not str:
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _permitted(decide, source_id, field, intended_use):
    request = {"source_id": source_id, "field": field, "field_path": field,
               "operation": intended_use, "intended_use": intended_use,
               "synthetic": True, "production": False}
    try:
        return callable(decide) and decide(request).allowed is True
    except Exception:
        return False


def manual_intake(submission, decide):
    """Prepare an attributed synthetic observation after per-field permission checks.

    Submission has ``intended_use``, ``checked_at`` and a list of source rows;
    each row has ``source_id``, ``observed_at`` and a ``values`` mapping.
    """
    if (type(submission) is not dict or not callable(decide)
            or type(submission.get("sources")) is not list
            or submission.get("synthetic") is not True
            or submission.get("intended_use") != "internal_research"
            or not _day(submission.get("checked_at"))):
        raise HardwareIntakeError("invalid_submission")
    claims = []
    for row in submission["sources"]:
        if (type(row) is not dict or type(row.get("source_id")) is not str
                or not row["source_id"] or not _day(row.get("observed_at"))
                or type(row.get("values")) is not dict):
            raise HardwareIntakeError("invalid_observation")
        if set(row["values"]) - _FIELDS:
            raise HardwareIntakeError("unsupported_field")
        for field in sorted(_FIELDS):
            if not _permitted(decide, row["source_id"], field, submission["intended_use"]):
                raise HardwareIntakeError("permission_denied")
    for row in submission["sources"]:
        for field in sorted(_FIELDS):
            claim = {"field": field, "source_id": row["source_id"],
                     "observed_at": row["observed_at"]}
            raw = row["values"].get(field)
            if (type(raw) is dict and type(raw.get("value")) in (int, float)
                    and type(raw.get("value")) is not bool and math.isfinite(raw["value"])
                    and raw.get("unit") in _UNITS[field]):
                claim.update(value=raw["value"], unit=raw["unit"], status="observed")
            else:
                claim.update(value=None, unit=None, status="unknown")
            claims.append(claim)
    grouped = {}
    for claim in claims:
        if claim["status"] == "observed":
            grouped.setdefault(claim["field"], set()).add((claim["value"], claim["unit"]))
    for claim in claims:
        if len(grouped.get(claim["field"], ())) > 1:
            claim["conflict"] = True
            claim["review_required"] = True
    return {"synthetic": True, "intended_use": submission["intended_use"],
            "claims": claims, "checked_at": submission["checked_at"],
            "publication_eligible": False}


def compare_observations(previous, current, checked_at):
    """Return check-only result for identical claims or an isolated review proposal."""
    if (type(previous) is not dict or type(current) is not dict
            or type(previous.get("claims")) is not list or type(current.get("claims")) is not list
            or not _day(checked_at)):
        raise HardwareIntakeError("invalid_comparison")
    def normalized(claims):
        return sorted(claims, key=lambda claim: repr(sorted(claim.items()))
                      if type(claim) is dict else repr(claim))

    if normalized(previous["claims"]) == normalized(current["claims"]):
        return {"status": "unchanged", "checked_at": checked_at,
                "publication_eligible": False}
    return {"status": "review_proposal", "checked_at": checked_at,
            "proposed_observation": deepcopy(current),
            "approved_observation_unchanged": deepcopy(previous),
            "publication_eligible": False}
