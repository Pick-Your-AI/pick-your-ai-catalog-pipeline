"""CP-04.01 connector manifest loading and checks (synthetic draft only).

A manifest declares what one adapter may do. It is not a source-use decision
and it grants no right. This module reads no network and no file other than
the repository schema.
"""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schemas" / "connector-manifest.schema.json"


class ManifestError(ValueError):
    """The manifest is not usable. Messages are fixed text and never echo input."""


def load_schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


_VALIDATOR = Draft202012Validator(load_schema())  # read once, at import


def _plain(value):
    """Return a deep plain-JSON copy; reject NaN, custom types and cycles."""
    return json.loads(json.dumps(value, allow_nan=False))


def _check(manifest):
    """Copy the manifest once, check that copy and return it with its errors."""
    try:
        manifest = _plain(manifest)
    except (TypeError, ValueError, RecursionError):
        return None, ["manifest is not plain JSON"]
    if not _VALIDATOR.is_valid(manifest):
        return None, ["manifest does not match schemas/connector-manifest.schema.json"]
    errors = []
    if any(type(value) is not int for value in manifest["quotas"].values()):
        errors.append("quota is not a whole number")
    declared = [entry["credential_id"] for entry in manifest["credentials"]]
    if len(declared) != len(set(declared)):
        errors.append("duplicate credential id")
    scope_ids = [scope["scope_id"] for scope in manifest["scopes"]]
    if len(scope_ids) != len(set(scope_ids)):
        errors.append("duplicate scope id")
    used = set()
    for scope in manifest["scopes"]:
        if not set(scope["credential_ids"]) <= set(declared):
            errors.append("scope refers to an undeclared credential")
        used.update(scope["credential_ids"])
        seen_dests = set()
        for dest in scope["destinations"]:
            prefix = dest["path_prefix"]
            if "//" in prefix or any(seg in (".", "..") for seg in prefix.split("/")):
                errors.append("destination path_prefix contains empty or dot segment")
            dest_key = (dest["host"], prefix.rstrip("/") or "/")
            if dest_key in seen_dests:
                errors.append("duplicate destination in scope")
            seen_dests.add(dest_key)
            if not set(dest.get("credential_ids", [])) <= set(scope["credential_ids"]):
                errors.append("destination refers to a credential outside its scope")
    if set(declared) - used:
        errors.append("declared credential is not used by any scope")
    return manifest, errors


def manifest_errors(manifest):
    """Return a list of fixed-text errors. An empty list means a usable manifest."""
    return _check(manifest)[1]


def load_manifest(manifest):
    """Validate and return a private deep copy that the caller cannot change later."""
    manifest, errors = _check(manifest)
    if errors:
        raise ManifestError(errors[0])
    return manifest
