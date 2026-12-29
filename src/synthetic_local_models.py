"""Offline adapter for explicitly synthetic Area 3 local-model metadata.

A declared licence is retained as a claim and never acts as a permission.
This module performs no acquisition or publication.
"""
from __future__ import annotations

from datetime import date

FIELDS = frozenset({"id", "revision", "license", "size_bytes", "source_date"})
_RECORD_KEYS = FIELDS
_DECISION_KEYS = {"synthetic", "source_id", "intended_use", "allowed", "fields"}


def _valid_date(value: object) -> bool:
    if type(value) is not str:
        return False
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return False
    return parsed.isoformat() == value


def _record(value: object) -> dict:
    if type(value) is not dict or set(value) != _RECORD_KEYS:
        raise ValueError("record_shape_invalid")
    for key in ("id", "revision", "license"):
        if type(value[key]) is not str or not value[key].strip():
            raise ValueError("record_field_invalid")
    if type(value["size_bytes"]) is not int or value["size_bytes"] < 0:
        raise ValueError("record_field_invalid")
    if not _valid_date(value["source_date"]):
        raise ValueError("source_date_invalid")
    return dict(value)


def evaluate(records, decision, *, source_id, intended_use, checked_on, prior=None):
    """Validate synthetic records and return a no-publication comparison result.

    The explicit decision must cover every allowed metadata field. ``prior`` is
    supplied approved synthetic data in this adapter's normalized shape.
    """
    if type(source_id) is not str or not source_id.strip() or type(intended_use) is not str or not intended_use.strip():
        raise ValueError("scope_invalid")
    if not _valid_date(checked_on):
        raise ValueError("checked_on_invalid")
    if type(records) is not list or not records:
        raise ValueError("records_invalid")
    normalized = [_record(item) for item in records]
    if len({r["id"] for r in normalized}) != len(normalized):
        raise ValueError("duplicate_id")
    if type(decision) is not dict or set(decision) != _DECISION_KEYS:
        raise ValueError("permission_decision_invalid")
    fields = decision["fields"]
    if (decision["synthetic"] is not True or decision["source_id"] != source_id
            or decision["intended_use"] != intended_use or decision["allowed"] is not True
            or type(fields) is not list
            or any(type(f) is not str or f not in FIELDS for f in fields)
            or len(fields) != len(set(fields)) or set(fields) != FIELDS):
        raise ValueError("permission_denied_or_out_of_scope")
    current = [{**r, "provenance": {"source_id": source_id, "source_date": r["source_date"]}}
               for r in normalized]
    if prior is None:
        return {"synthetic": True, "status": "proposal", "requires_review": True,
                "publication": "never", "records": current}
    if type(prior) is not list or not prior:
        raise ValueError("prior_invalid")
    previous = [_record(item) for item in prior]
    if len({r["id"] for r in previous}) != len(previous):
        raise ValueError("prior_duplicate_id")
    if previous == normalized:
        return {"check_date": checked_on}
    return {"synthetic": True, "status": "proposal", "requires_review": True,
            "publication": "never", "checked_on": checked_on, "records": current,
            "prior_source_dates": {r["id"]: r["source_date"] for r in previous}}
