"""Offline intake for explicitly synthetic benchmark score fixtures (CP-04.04).

This module never fetches, writes a release, or treats a fixture permission as
real authority. Each score and its complete benchmark conditions remains a
separate review proposal.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date
import math


class IntakeError(ValueError):
    """Invalid or unauthorized synthetic intake."""


REQUIRED = frozenset({"id", "source_date", "benchmark", "version", "metric", "unit",
                      "conditions", "value"})
USES = frozenset({"collect", "keep", "show", "redistribute", "commercial"})


def _iso_day(value):
    if type(value) is not str:
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _validate_record(record):
    if type(record) is not dict or set(record) != REQUIRED:
        raise IntakeError("score record is incomplete")
    if not all(type(record[k]) is str and record[k].strip() for k in
               ("id", "benchmark", "version", "metric", "unit")):
        raise IntakeError("score identity or metric is missing")
    if (not record["id"].startswith("urn:pya:synthetic:")
            or not record["benchmark"].startswith("urn:pya:synthetic:")):
        raise IntakeError("only explicitly synthetic score identities are accepted")
    if not _iso_day(record["source_date"]):
        raise IntakeError("source date is missing or invalid")
    if type(record["conditions"]) is not dict or not record["conditions"]:
        raise IntakeError("evaluation conditions are missing")
    value = record["value"]
    if (type(value) not in (int, float, str) or type(value) is bool
            or (type(value) is str and not value.strip())
            or (type(value) is float and not math.isfinite(value))):
        raise IntakeError("score value is invalid")


def _permissions(records, permissions, requested_use):
    if type(requested_use) is not str or requested_use not in USES or type(permissions) is not dict:
        raise IntakeError("permission is missing")
    for record in records:
        fields = permissions.get(record["id"])
        if type(fields) is not dict:
            raise IntakeError("field permission is missing")
        for field in REQUIRED:
            decision = fields.get(field)
            if type(decision) is not dict or decision.get(requested_use) is not True:
                raise IntakeError("field permission denied or out of scope")


def ingest(records, *, permissions, requested_use, checked_on, manual=False, requires_manual=False,
           prior=None):
    """Validate local synthetic score records and return unchanged/proposal result.

    Permissions are explicit per record field and requested use. If terms
    require human reading, callers must mark this as manual intake. No input is
    published; changed data yields a review proposal.
    """
    if requires_manual and manual is not True:
        raise IntakeError("manual intake required")
    if not _iso_day(checked_on):
        raise IntakeError("check date is invalid")
    if type(records) not in (list, tuple) or not records:
        raise IntakeError("score records are missing")
    copied = [deepcopy(r) for r in records]
    for item in copied:
        _validate_record(item)
    if len({r["id"] for r in copied}) != len(copied):
        raise IntakeError("duplicate score id")
    _permissions(copied, permissions, requested_use)
    if prior is not None:
        if type(prior) is not dict or type(prior.get("records")) is not list:
            raise IntakeError("prior fixture is invalid")
        if copied == prior["records"]:
            return {"status": "unchanged", "checked_on": checked_on,
                    "source_dates": [r["source_date"] for r in copied], "published": False}
    return {"status": "review_required", "proposal": {"records": copied,
            "prior_id": prior.get("id") if type(prior) is dict else None,
            "requested_use": requested_use, "synthetic": True}, "published": False}
