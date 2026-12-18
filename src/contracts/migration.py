"""CP-02.03 version dispatch and reversible migration packets (synthetic only).

Offline helpers. They do not fetch, publish or accept anything. A synthetic
manifest never satisfies a production request, and a synthetic consumer
acceptance never counts as a real receiving-owner acceptance.

Rules enforced here:
- Dispatch reads only a version the manifest lists as supported or deprecated.
  Unknown and retired versions are rejected.
- A migration keeps the original bytes, a SHA-256 of them, and every original
  id and provenance link. It only renames or drops fields. It never adds a
  field, so no default value can be injected.
- A dropped field is recorded in the packet, not lost.
- On any failure the caller keeps the old active state. ``migrate`` returns a
  new state and never changes its input.
- Numbers are compared as exact text and exact integers. Floats are rejected.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from src.security.input_controls import UnsafeJSONError, parse_untrusted_json

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schemas" / "contract-manifest.schema.json"
ID_KEYS = ("id", "source_id", "material_id", "claim_id")


class MigrationError(ValueError):
    """A fixed-code refusal. The message never echoes caller data."""


def _refuse_decimals(value):
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, Decimal):
            raise MigrationError("float_not_exact")
        if isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)


def parse_exact(raw):
    """Parse JSON bytes with the shared bounded parser.

    Integers stay exact; floats, duplicates, oversized input and excessive
    structure are refused with a fixed code.
    """
    try:
        value = parse_untrusted_json(raw)
    except (UnsafeJSONError, ValueError, RecursionError):
        raise MigrationError("not_json") from None
    _refuse_decimals(value)
    return value


def manifest_errors(manifest):
    """Fixed-text errors for a manifest; an empty list means usable."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    if not Draft202012Validator(schema).is_valid(manifest):
        return ["manifest_schema_invalid"]
    errors = []
    versions = {v["version"]: v for v in manifest["versions"]}
    if len(versions) != len(manifest["versions"]):
        errors.append("duplicate_version")
    ids = [m["id"] for m in manifest["migrations"]]
    if len(ids) != len(set(ids)):
        errors.append("duplicate_migration_id")
    by_id = {m["id"]: m for m in manifest["migrations"]}
    for m in manifest["migrations"]:
        if m["from_version"] not in versions or m["to_version"] not in versions:
            errors.append("migration_unknown_version")
        elif versions[m["to_version"]]["frozen"]:
            errors.append("migration_targets_frozen_version")
        step_fields = {s["field"] for s in m["steps"]}
        for step in m["steps"]:
            if (step["op"] == "rename") != ("to" in step):
                errors.append("step_shape_invalid")
            elif step["op"] == "rename" and step["to"] in step_fields:
                errors.append("rename_target_is_step_field")
        acc = m["consumer_acceptance"]
        if (acc["status"] == "accepted") != (acc["ref"] is not None):
            errors.append("acceptance_ref_mismatch")
        if m["reversible"] and any(s["op"] == "drop" for s in m["steps"]):
            errors.append("reversible_migration_drops_field")
    for c in manifest["changes"]:
        if c["from_version"] not in versions or c["to_version"] not in versions:
            errors.append("change_unknown_version")
        if c["compatibility_class"] == "breaking_shared_wire" and c["migration_id"] is None:
            errors.append("breaking_change_without_migration")
        if c["compatibility_class"] == "additive_pipeline" and c["migration_id"] is not None:
            errors.append("additive_change_with_migration")
        if c["migration_id"] is not None:
            m = by_id.get(c["migration_id"])
            if m is None or (m["from_version"], m["to_version"]) != (c["from_version"], c["to_version"]):
                errors.append("change_migration_mismatch")
    return errors


def dispatch(manifest, version):
    """Return 'read', 'read_deprecated' or a 'reject_*' code. Unknown denies."""
    if manifest_errors(manifest):
        return "reject_manifest_invalid"
    if type(version) is not str:
        return "reject_unknown_version"
    for entry in manifest["versions"]:
        if entry["version"] == version:
            return {"supported": "read", "deprecated": "read_deprecated",
                    "retired": "reject_retired_version"}[entry["status"]]
    return "reject_unknown_version"


@dataclass(frozen=True)
class State:
    """One active record state. It is replaced only by a successful migration."""

    version: str
    raw: bytes
    packet: dict | None = None
    contract_id: str | None = None
    manifest_id: str | None = None


def initial_state(manifest, version, raw):
    if dispatch(manifest, version) not in ("read", "read_deprecated"):
        raise MigrationError("version_not_readable")
    if type(parse_exact(raw)) is not dict:
        raise MigrationError("record_not_object")
    return State(
        version,
        bytes(raw),
        contract_id=manifest["contract_id"],
        manifest_id=manifest["manifest_id"],
    )


def _collect_ids(value, out):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ID_KEYS and type(item) is str:
                out.append((key, item))
            _collect_ids(item, out)
    elif isinstance(value, list):
        for item in value:
            _collect_ids(item, out)
    return out


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def migrate(manifest, state, to_version, *, production=False):
    """Return a new State at ``to_version``. Raise MigrationError; keep ``state`` unchanged."""
    if manifest_errors(manifest):
        raise MigrationError("manifest_invalid")
    if production:
        raise MigrationError("synthetic_manifest_in_production")
    if type(state) is not State:
        raise MigrationError("state_invalid")
    if state.contract_id != manifest["contract_id"]:
        raise MigrationError("contract_mismatch")
    if state.manifest_id != manifest["manifest_id"]:
        raise MigrationError("manifest_mismatch")
    if dispatch(manifest, state.version) not in ("read", "read_deprecated"):
        raise MigrationError("source_version_not_readable")
    if dispatch(manifest, to_version) != "read":
        raise MigrationError("target_version_not_supported")
    found = [m for m in manifest["migrations"]
             if m["from_version"] == state.version and m["to_version"] == to_version]
    if len(found) != 1:
        raise MigrationError("no_unique_migration")
    migration = found[0]
    if migration["consumer_acceptance"]["status"] != "accepted":
        raise MigrationError("consumer_acceptance_missing")

    source = parse_exact(state.raw)
    result = dict(source)
    dropped = {}
    for step in migration["steps"]:
        field = step["field"]
        if field not in result:
            raise MigrationError("step_field_missing")
        if field in ID_KEYS or (step["op"] == "rename" and step["to"] in ID_KEYS):
            raise MigrationError("id_changed")
        if step["op"] == "drop":
            dropped[field] = result.pop(field)
        else:
            if step["to"] in result:
                raise MigrationError("rename_target_exists")
            result[step["to"]] = result.pop(field)

    if sorted(_collect_ids(source, [])) != sorted(_collect_ids(result, [])):
        raise MigrationError("id_changed")

    raw = _canonical(result)
    if parse_exact(raw) != result:
        raise MigrationError("round_trip_mismatch")
    packet = {
        "contract_id": manifest["contract_id"],
        "manifest_id": manifest["manifest_id"],
        "migration_id": migration["id"],
        "transform_version": migration["transform_version"],
        "from_version": state.version,
        "to_version": to_version,
        "reversible": migration["reversible"],
        "consumer_acceptance_ref": migration["consumer_acceptance"]["ref"],
        "original_sha256": hashlib.sha256(state.raw).hexdigest(),
        "original_bytes": state.raw,
        "dropped_fields": dropped,
        "synthetic": True,
    }
    return State(
        to_version,
        raw,
        packet,
        contract_id=manifest["contract_id"],
        manifest_id=manifest["manifest_id"],
    )


def rollback(state):
    """Return the exact original state from a migration packet, or refuse."""
    packet = state.packet
    if packet is None or not packet["reversible"]:
        raise MigrationError("not_reversible")
    original = packet["original_bytes"]
    if hashlib.sha256(original).hexdigest() != packet["original_sha256"]:
        raise MigrationError("original_bytes_corrupt")
    if (packet.get("contract_id") is None or packet.get("manifest_id") is None
            or packet.get("contract_id") != state.contract_id
            or packet.get("manifest_id") != state.manifest_id):
        raise MigrationError("binding_mismatch")
    return State(
        packet["from_version"],
        original,
        contract_id=state.contract_id,
        manifest_id=state.manifest_id,
    )
