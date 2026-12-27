"""Deterministic synthetic intake of manual and repository research packets (CP-04.03).

A packet is a claim, never clearance. This module never opens a path, follows a
link or opens a network connection. The only success state is `queued_for_review`;
rights, schema and review gates still apply later and are not run here.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any, MutableMapping

from jsonschema import Draft202012Validator

from src.security.input_controls import UnsafeJSONError, parse_untrusted_json

MAX_BYTES = 65_536
_SCHEMA = json.loads((Path(__file__).resolve().parents[3] / "schemas/manual-submission.schema.json").read_bytes())
_VALIDATOR = Draft202012Validator(_SCHEMA)
_CLEARANCE_WORDS = re.compile(r"clear|approv|grant|licen[sc]e|permit|receipt|review", re.I)
_DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_SEGMENT = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9_-])?\Z")


def _safe_path(path: str) -> bool:
    if "\\" in path or "\x00" in path or path.startswith("/"):
        return False
    segments = path.split("/")
    for part in segments:
        if part in ("", ".", "..") or _SEGMENT.fullmatch(part) is None:
            return False
        if part.split(".")[0].lower() in _DEVICES:
            return False
    return True


def _receipt(status: str, packet_sha: str | None, errors: list[str], **extra: Any) -> dict[str, Any]:
    # Error codes never copy submitted values.
    return {"synthetic": True, "status": status, "packet_sha256": packet_sha,
            "errors": sorted(set(errors)), "rights_cleared": False, "review_complete": False, **extra}


def _schema_error_codes(packet: dict[str, Any]) -> list[str]:
    errors = []
    for failure in _VALIDATOR.iter_errors(packet):
        # receive() already gives missing and unknown top-level keys specific codes.
        if not failure.absolute_path and failure.validator in ("required", "additionalProperties"):
            continue
        if failure.validator == "required":
            # This schema uses fixed object keys and array indexes at every level.
            path = tuple(str(part) for part in failure.absolute_path)
            errors.extend(
                "missing_field:" + ".".join((*path, name))
                for name in failure.validator_value
                if name not in failure.instance
            )
        else:
            errors.append("invalid_schema")
    return errors


def receive(raw: bytes, seen: MutableMapping[str, str]) -> dict[str, Any]:
    """Return a deterministic receipt for one packet.

    `seen` maps packet sha256 to the first submission id. A repeat returns
    `duplicate` and keeps the original identity. Only an accepted packet is added.
    """
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES:
        return _receipt("rejected", None, ["invalid_payload_size"])
    sha = hashlib.sha256(raw).hexdigest()
    try:
        packet = parse_untrusted_json(raw, max_bytes=MAX_BYTES, max_depth=8, max_nodes=1024)
    except UnsafeJSONError:
        return _receipt("rejected", sha, ["invalid_bounded_json"])
    if not isinstance(packet, dict):
        return _receipt("rejected", sha, ["invalid_schema"])
    errors: list[str] = []
    for key in packet:
        if key not in _SCHEMA["properties"]:
            errors.append("forged_clearance" if _CLEARANCE_WORDS.search(str(key)) else "unknown_field")
    for name in _SCHEMA["required"]:
        if name != "source_use_ref" and name not in packet:
            errors.append("missing_field:" + name)
    if packet.get("source_use_ref") is None:
        errors.append("missing_authority:source_use_ref")
    errors.extend(_schema_error_codes(packet))
    if not errors:
        paths = [f["path"] for f in packet["source"]["files"]]
        if not all(_safe_path(p) for p in paths):
            errors.append("unsafe_path")
        # Windows and macOS ignore case, and a file cannot share its path with a folder.
        names = [p.lower() for p in paths]
        if len(set(names)) != len(names) or any(a.startswith(b + "/") for a in names for b in names):
            errors.append("duplicate_path")
        if sum(f["size_bytes"] for f in packet["source"]["files"]) > 4_194_304:
            errors.append("oversized_archive")
    if errors:
        return _receipt("rejected", sha, errors)
    if sha in seen:
        return _receipt("duplicate", sha, [], original_submission_id=seen[sha])
    seen[sha] = packet["submission_id"]
    return _receipt("queued_for_review", sha, [], submission_id=packet["submission_id"],
                    metadata_only=packet["metadata_only"], intended_use=packet["intended_use"])
