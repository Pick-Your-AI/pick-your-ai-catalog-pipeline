"""Offline synthetic candidate mapping proposals (Refs #217).

This module accepts only caller-supplied synthetic data. It never fetches,
resolves, approves, merges, or publishes a mapping.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Mapping, Sequence
from typing import Any

_URN = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,127}\Z")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
class SyntheticNamesError(ValueError):
    """Fixed-text input or permission error."""


def _copy_map(value: Any, message: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise SyntheticNamesError(message)
    return copy.deepcopy(dict(value))


def _date(value: Any) -> bool:
    if not isinstance(value, str) or _DATE.fullmatch(value) is None:
        return False
    try:
        from datetime import date
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _permitted(permissions: Any, field: str, use: str) -> bool:
    if not isinstance(permissions, Mapping):
        return False
    grant = permissions.get(field)
    return (isinstance(grant, Mapping) and grant.get("synthetic") is True
            and grant.get("status") == "explicit"
            and isinstance(grant.get("uses"), Sequence)
            and not isinstance(grant.get("uses"), (str, bytes)) and use in grant["uses"])


def propose(task: Any, candidates: Any, permissions: Any, *, use: str = "internal_use") -> list[dict[str, Any]]:
    """Return unresolved per-candidate proposals after checking field permissions.

    Candidate shape: synthetic, id, name, provenance, source_date.
    Permissions map each accessed field to {synthetic: true, status: explicit,
    uses: [...]}. Every result requires human review, including exact-name hits.
    """
    if not isinstance(use, str) or not use.strip():
        raise SyntheticNamesError("invalid task or use")
    if not _permitted(permissions, "task", use):
        raise SyntheticNamesError("field permission denied")
    if not isinstance(task, str) or not task.strip():
        raise SyntheticNamesError("invalid task or use")
    if not isinstance(candidates, Sequence) or isinstance(candidates, (str, bytes)):
        raise SyntheticNamesError("invalid candidates")
    out = []
    for raw in candidates:
        if not isinstance(raw, Mapping):
            raise SyntheticNamesError("invalid candidate")
        required = ("id", "name", "provenance", "source_date")
        fields = set(raw)
        if fields != {*required, "synthetic"}:
            raise SyntheticNamesError("invalid candidate")
        for field in fields:
            if not _permitted(permissions, field, use):
                raise SyntheticNamesError("field permission denied")
        c = _copy_map(raw, "invalid candidate")
        if c["synthetic"] is not True or not isinstance(c["id"], str) or _URN.fullmatch(c["id"]) is None:
            raise SyntheticNamesError("invalid candidate")
        if not isinstance(c["name"], str) or not c["name"].strip() or not isinstance(c["provenance"], str) or not c["provenance"] or not _date(c["source_date"]):
            raise SyntheticNamesError("invalid candidate")
        exact = c["name"] == task
        out.append({"synthetic": True, "task": task, "candidate_id": c["id"], "name": c["name"],
                    "provenance": c["provenance"], "source_date": c["source_date"],
                    "match": "exact_name" if exact else "candidate", "status": "unresolved",
                    "needs_review": True, "approved": False, "published": False})
    return out


def compare(observation: Mapping[str, Any], prior: Mapping[str, Any], *, checked_on: str,
            permissions: Any, use: str = "internal_use") -> dict[str, Any]:
    """Compare supplied synthetic snapshots; return check-only or review proposal."""
    if not isinstance(observation, Mapping) or not isinstance(prior, Mapping):
        raise SyntheticNamesError("invalid synthetic snapshot")
    fields = set(observation) | set(prior)
    if not all(isinstance(field, str) for field in fields):
        raise SyntheticNamesError("invalid synthetic snapshot")
    if not isinstance(use, str) or not use.strip():
        raise SyntheticNamesError("invalid use")
    for field in fields:
        if not _permitted(permissions, field, use):
            raise SyntheticNamesError("field permission denied")
    current = _copy_map(observation, "invalid observation")
    old = _copy_map(prior, "invalid prior")
    if not _date(checked_on):
        raise SyntheticNamesError("invalid check date")
    for item in (current, old):
        if item.get("synthetic") is not True or not isinstance(item.get("id"), str) or _URN.fullmatch(item["id"]) is None or not _date(item.get("source_date")):
            raise SyntheticNamesError("invalid synthetic snapshot")
    if current["id"] != old["id"]:
        raise SyntheticNamesError("identity mismatch")
    if current == old:
        return {"synthetic": True, "id": old["id"], "checked_on": checked_on}
    return {"synthetic": True, "id": current["id"], "status": "unresolved", "needs_review": True,
            "prior": old, "observation": current, "source_dates": [old["source_date"], current["source_date"]],
            "approved_record_changed": False}
