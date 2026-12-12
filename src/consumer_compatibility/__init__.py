"""Synthetic-only CP-12.04 consumer compatibility matrix proposal.

This module computes, for an offline synthetic matrix, which declared consumer
versions can read which declared releases. It never records receiving
acceptance, never grants all-client support, performs no file or network I/O
after import, and cannot authorize publication or a release transition.
"""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA_PATH = (Path(__file__).resolve().parents[2]
               / "schemas" / "v0.1" / "consumer-compatibility.schema.json")
_SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
Draft202012Validator.check_schema(_SCHEMA)
_VALIDATOR = Draft202012Validator(_SCHEMA)

MAX_MATRIX_BYTES = 131_072
MAX_DEPTH = 32
MAX_NODES = 10_000
PLATFORMS = ("website", "apple", "android")

INCOMPATIBLE = "incompatible"
UNVERIFIED = "declared_compatible_unverified"
REHEARSAL = "declared_compatible_rehearsal_only"


class CompatibilityError(ValueError):
    """Fixed diagnostics only; untrusted input text is never copied into a message."""


def _no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CompatibilityError("duplicate key")
        result[key] = value
    return result


def _no_constant(_value):
    raise CompatibilityError("non-JSON number")


def _no_float(_value):
    raise CompatibilityError("fractional or exponent number")


def _within_bounds(value) -> bool:
    stack = [(value, 0)]
    nodes = 0
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if nodes > MAX_NODES or depth > MAX_DEPTH:
            return False
        if type(item) is dict:
            stack.extend((key, depth + 1) for key in item)
            stack.extend((child, depth + 1) for child in item.values())
        elif type(item) is list:
            stack.extend((child, depth + 1) for child in item)
    return True


def load_matrix(raw: bytes) -> dict:
    """Parse and check untrusted matrix bytes. Raise CompatibilityError on any defect."""
    if type(raw) is not bytes:
        raise CompatibilityError("matrix input must be bytes")
    if len(raw) > MAX_MATRIX_BYTES:
        raise CompatibilityError("matrix exceeds byte limit")
    try:
        text = raw.decode("utf-8", errors="strict")
        matrix = json.loads(text, object_pairs_hook=_no_duplicates,
                            parse_constant=_no_constant, parse_float=_no_float)
    except CompatibilityError:
        raise CompatibilityError("malformed matrix") from None
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise CompatibilityError("malformed matrix") from None
    if not _within_bounds(matrix):
        raise CompatibilityError("matrix exceeds structural limit")
    if not _VALIDATOR.is_valid(matrix):
        raise CompatibilityError("matrix does not satisfy draft schema")
    _check_semantics(matrix)
    return matrix


def _check_semantics(matrix: dict) -> None:
    release_ids = [release["release_id"] for release in matrix["releases"]]
    if len(set(release_ids)) != len(release_ids):
        raise CompatibilityError("duplicate release identity")
    for release in matrix["releases"]:
        fields = set(release["fields"])
        if not set(release["mandatory_fields"]) <= fields:
            raise CompatibilityError("mandatory field is not a release field")
        if not set(release["enum_values"]) <= fields:
            raise CompatibilityError("enumerated field is not a release field")
    rows = [(row["consumer"], row["consumer_version"]) for row in matrix["consumers"]]
    if len(set(rows)) != len(rows):
        raise CompatibilityError("duplicate consumer version row")
    known = set(release_ids)
    for row in matrix["consumers"]:
        if not set(row["required_fields"]) <= set(row["readable_fields"]):
            raise CompatibilityError("required field is not readable by its consumer")
        if not set(row["known_enum_values"]) <= set(row["readable_fields"]):
            raise CompatibilityError("enumerated field is not readable by its consumer")
        evidence = [item["release_id"] for item in row["receiving_evidence"]]
        if len(set(evidence)) != len(evidence) or not set(evidence) <= known:
            raise CompatibilityError("evidence references an unknown or repeated release")
    paths = [(item["consumer"], item["path"]) for item in matrix["unsupported_paths"]]
    if len(set(paths)) != len(paths):
        raise CompatibilityError("duplicate unsupported path")


def assess_cell(matrix: dict, release_id: str, consumer: str, consumer_version: str) -> dict:
    """Return the declared outcome for one release and one consumer version.

    Unknown contract versions, enum values the consumer does not know, mandatory
    release fields the consumer cannot read, and consumer-required fields the
    release does not supply each make the cell incompatible. A compatible
    declaration is never "supported": the best outcome is rehearsal only.
    """
    release = _one(matrix["releases"], lambda r: r["release_id"] == release_id)
    row = _one(matrix["consumers"], lambda c: (c["consumer"], c["consumer_version"])
               == (consumer, consumer_version))
    reasons = []
    if release["contract_version"] not in row["accepted_contract_versions"]:
        reasons.append("unaccepted_contract_version")
    readable = set(row["readable_fields"])
    if any(field not in readable for field in release["mandatory_fields"]):
        reasons.append("unreadable_mandatory_field")
    if any(field not in release["fields"] for field in row["required_fields"]):
        reasons.append("missing_required_field")
    for field, values in release["enum_values"].items():
        if field not in readable:
            continue
        known = set(row["known_enum_values"].get(field, ()))
        if any(value not in known for value in values):
            reasons.append("unknown_enum_value")
            break
    if reasons:
        outcome = INCOMPATIBLE
    elif any(item["release_id"] == release_id for item in row["receiving_evidence"]):
        outcome = REHEARSAL
    else:
        outcome = UNVERIFIED
    return {"release_id": release_id, "consumer": consumer,
            "consumer_version": consumer_version, "outcome": outcome,
            "reasons": reasons, "receiving_acceptance": "unknown",
            "synthetic": True}


def compatibility_table(matrix: dict) -> list:
    """Every release x consumer-version cell, in declared order."""
    return [assess_cell(matrix, release["release_id"], row["consumer"], row["consumer_version"])
            for release in matrix["releases"] for row in matrix["consumers"]]


def all_client_support_claim(matrix: dict, release_id: str) -> dict:
    """Decide whether a release may claim support for every client. Always denied here.

    A claim needs an accepted receiving receipt from each of website, Apple and
    Android at an exact version. This draft has no field that can carry such a
    receipt, so the claim is denied with the reason for every platform.
    """
    _one(matrix["releases"], lambda r: r["release_id"] == release_id)
    reasons = []
    for platform in PLATFORMS:
        rows = [row for row in matrix["consumers"] if row["consumer"] == platform]
        if not rows:
            reasons.append(platform + ": no consumer version row")
            continue
        outcomes = {assess_cell(matrix, release_id, platform, row["consumer_version"])["outcome"]
                    for row in rows}
        if outcomes == {INCOMPATIBLE}:
            reasons.append(platform + ": no declared compatible consumer version")
        reasons.append(platform + ": no accepted receiving receipt")
    return {"release_id": release_id, "claim_permitted": False,
            "reasons": reasons, "synthetic": True}


def _one(items, predicate):
    matches = [item for item in items if predicate(item)]
    if len(matches) != 1:
        raise CompatibilityError("unknown release or consumer version")
    return matches[0]
