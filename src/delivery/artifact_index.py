"""Synthetic-only CP-10.04 delivery index and object integrity checks.

This module performs no network or object I/O (aside from reading its
packaged local schema). It does not fetch, host, sign, authenticate or
publish anything. It checks bytes that a caller already holds against an index
entry. Current/latest aliases and anonymous public mirrors are not modeled
because they await decision D-012; the schema accepts only the explicit value
"not_authorized" for both.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).resolve().parents[2] / "schemas" / "delivery-index.schema.json"
MAX_OBJECT_BYTES = 1_073_741_824


class IndexError_(ValueError):
    """Untrusted data is never interpolated into an error message."""


def validate_index(index: object) -> dict:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    if not Draft202012Validator(schema).is_valid(index):
        raise IndexError_("invalid synthetic delivery index")
    for entry in index["entries"]:
        parts = entry["object_path"].split("/")
        if len(parts) != 3 or parts[0] != "versions" or parts[1] != entry["revision"]:
            raise IndexError_("object path revision mismatch")
    keys = [(e["artifact_id"], e["revision"]) for e in index["entries"]]
    paths = [e["object_path"] for e in index["entries"]]
    if len(set(keys)) != len(keys) or len(set(paths)) != len(paths):
        raise IndexError_("duplicate version or object path")
    if any(type(e["size_bytes"]) is not int for e in index["entries"]):
        raise IndexError_("noncanonical size")
    return index


def etag(entry: dict) -> str:
    """Strong ETag derived only from the pinned content hash."""
    return '"sha256-' + entry["sha256"] + '"'


def lookup(index: dict, artifact_id: str, revision: str, withheld: frozenset = frozenset()) -> dict:
    """Return one entry or deny. A withheld or unknown version is never served.

    `withheld` is a collection of "artifact_id@revision" strings, such as the change
    feed state's `withheld_versions`. Any other shape is refused: it could match
    nothing and let a withdrawn version through.
    """
    validate_index(index)
    if not isinstance(artifact_id, str) or not isinstance(revision, str):
        raise IndexError_("version unavailable")
    if (not isinstance(withheld, (set, frozenset, list, tuple))
            or not all(isinstance(version, str) for version in withheld)):
        raise IndexError_("invalid withheld versions")
    if artifact_id + "@" + revision in withheld:
        raise IndexError_("version unavailable")
    for entry in index["entries"]:
        if entry["artifact_id"] == artifact_id and entry["revision"] == revision:
            return entry
    raise IndexError_("version unavailable")


def verify_object(entry: dict, data: bytes) -> dict:
    """Accept only a complete object whose size and SHA-256 match the entry."""
    if not isinstance(data, (bytes, bytearray)):
        raise IndexError_("object must be bytes")
    if len(data) != entry["size_bytes"]:
        raise IndexError_("incomplete or oversized object")
    if hashlib.sha256(bytes(data)).hexdigest() != entry["sha256"]:
        raise IndexError_("object hash mismatch")
    return {"artifact_id": entry["artifact_id"], "revision": entry["revision"],
            "etag": etag(entry), "verified": True, "delivery_authorized": False,
            "publication_eligible": False}


def verify_ranges(entry: dict, parts: list) -> dict:
    """Assemble (offset, bytes) parts; accept only exact, gap-free, complete coverage.

    A partial download is never a verified object until the whole is hashed.
    """
    if not isinstance(parts, (list, tuple)):
        raise IndexError_("range gap, overlap or invalid part")
    validated = []
    for item in parts:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise IndexError_("range gap, overlap or invalid part")
        offset, chunk = item
        if type(offset) is not int or offset < 0 or not isinstance(chunk, (bytes, bytearray)):
            raise IndexError_("range gap, overlap or invalid part")
        validated.append((offset, bytes(chunk)))
    position = 0
    chunks = []
    # An empty part sorts before data at the same offset, so arrival order never changes the result.
    for offset, chunk in sorted(validated, key=lambda p: (p[0], len(p[1]))):
        if offset != position:
            raise IndexError_("range gap, overlap or invalid part")
        chunks.append(chunk)
        position += len(chunk)
        if position > entry["size_bytes"]:
            raise IndexError_("incomplete or oversized object")
    return verify_object(entry, b"".join(chunks))


def check_single_manifest(entries: list) -> str:
    """A client set must come from exactly one release manifest."""
    manifests = {e["release_manifest_id"] for e in entries}
    if len(manifests) != 1:
        raise IndexError_("records from different release manifests")
    return next(iter(manifests))
