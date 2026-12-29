"""Offline synthetic API price identity qualification rehearsal (#217)."""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

from src.identity.resolution import propose

_URN = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,127}\Z")
_CONTEXT = ("provider", "model", "modality", "unit", "currency", "region")


class QualificationError(ValueError):
    """Malformed synthetic input; submitted values are not included in errors."""


def _records(values: Iterable[Mapping[str, Any]], side: str) -> list[dict[str, Any]]:
    if isinstance(values, (str, bytes, Mapping)):
        raise QualificationError("records must be an iterable of records")
    try:
        rows = list(values)
    except TypeError as exc:
        raise QualificationError("records must be an iterable of records") from exc
    if len(rows) > 4096:
        raise QualificationError("too many records")
    out = []
    for row in rows:
        if (not isinstance(row, Mapping) or not isinstance(row.get("id"), str)
                or _URN.fullmatch(row["id"]) is None or row.get("synthetic") is not True):
            raise QualificationError("malformed synthetic price record")
        if any(not isinstance(row.get(k), str) or not row[k] for k in _CONTEXT):
            raise QualificationError("malformed price context")
        for key in ("effective_start", "effective_end"):
            if key not in row or (row[key] is not None and not isinstance(row[key], str)):
                raise QualificationError("malformed effective date")
            if row[key] is not None:
                try:
                    if date.fromisoformat(row[key]).isoformat() != row[key]:
                        raise ValueError
                except ValueError as exc:
                    raise QualificationError("malformed effective date") from exc
        out.append(dict(row))
    return out


def qualify_prices(left: Iterable[Mapping[str, Any]], right: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Return deterministic candidate classifications; every candidate needs human review.

    Record shape: synthetic URN ``id``, ``synthetic: true``, string context keys
    provider/model/modality/unit/currency/region, optional price, and explicitly
    supplied string-or-None effective_start/effective_end dates.
    """
    a, b = _records(left, "left"), _records(right, "right")
    ids = [r["id"] for r in a + b]
    if len(ids) != len(set(ids)):
        raise QualificationError("duplicate synthetic identifier")
    # Give the existing proposal facility identity-only records. Context gating
    # avoids proposing price identities across incompatible comparisons.
    eligible = [r for r in a + b if all(r[k] for k in _CONTEXT)]
    proposals = propose([
        {"id": r["id"], "kind": "api_price", "label": r.get("label", r["model"]),
         "external_ids": r.get("external_ids", [])}
        for r in eligible
    ])
    by_left: dict[str, list[dict[str, Any]]] = {r["id"]: [] for r in a}
    left_ids, right_ids = {r["id"] for r in a}, {r["id"] for r in b}
    for p in proposals:
        if p["left"] in left_ids and p["right"] in right_ids:
            left_id, right_id = p["left"], p["right"]
        elif p["right"] in left_ids and p["left"] in right_ids:
            left_id, right_id = p["right"], p["left"]
        else:
            continue
        # Price identity comparisons require an exact shared pricing context.
        left_record = next(r for r in a if r["id"] == left_id)
        right_record = next(r for r in b if r["id"] == right_id)
        if any(left_record[k] != right_record[k] for k in _CONTEXT):
            continue
        by_left[left_id].append({"id": right_id, "reasons": p["reasons"],
                                 "needs_human_review": True})
    results = []
    for r in sorted(a, key=lambda x: x["id"]):
        candidates = sorted(by_left[r["id"]], key=lambda x: x["id"])
        results.append({"record_id": r["id"], "observation": r,
                        "status": "no_candidate" if not candidates else "single_candidate" if len(candidates) == 1 else "multiple_candidates",
                        "candidates": candidates})
    return {"synthetic": True, "records": results}
