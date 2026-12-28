"""Deterministic synthetic snapshot builds for CP-10.01 (draft proposal).

The builder turns one synthetic source set into byte-stable outputs: a
canonical catalog, a deterministic gzip projection, an index and a manifest
that binds them. It performs no I/O, network access, signing, promotion,
rights clearance or review. A synthetic "accepted" decision in the input is a
fixture state, not a CP-08.01 review outcome, and it never satisfies a real
publication gate. Every manifest is synthetic, unsigned and not publication
eligible. Signing custody (D-011) and current-pointer semantics (D-012) stay
open; this module does not decide or imitate them.
"""
from __future__ import annotations

from decimal import Decimal
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import zlib

from jsonschema import Draft202012Validator

from src.security.input_controls import UnsafeJSONError, parse_untrusted_json

BUILDER = "pya-synthetic-snapshot-builder"
BUILD_VERSION = "0.1.0"
SOURCE_SCHEMA_VERSION = "catalog-pipeline-snapshot-source-draft-0.1.0"
MANIFEST_SCHEMA_VERSION = "catalog-pipeline-snapshot-manifest-draft-0.1.0"
CATALOG_SCHEMA_VERSION = "catalog-pipeline-snapshot-catalog-draft-0.1.0"
INDEX_SCHEMA_VERSION = "catalog-pipeline-snapshot-index-draft-0.1.0"
CANONICAL_ENCODING = "json-sorted-keys-compact-utf8-lf-v1"
COMPRESSION = "gzip-level9-mtime0-os255-noname-v1"
COMPONENTS = ("catalog_snapshot", "dependency_graph", "pricebook", "ruleset")
OUTCOMES = ("accepted", "deferred", "rejected")
OUTPUT_NAMES = ("catalog.json", "catalog.json.gz", "index.json", "manifest.json")
MAX_SOURCE_BYTES = 4_194_304
MAX_NODES = 200_000
MAX_RECORDS = 10_000
MAX_DECISIONS = 20_000
LIMITATIONS = (
    "Synthetic build only: no real data, rights clearance, independent review or consumer acceptance.",
    "Unsigned: signing custody is an open decision (D-011) and is outside this build step.",
    "Not current or published: no channel, pointer or mirror is selected (D-012 is open).",
    "Hashes identify bytes; they do not establish truth, rights or reuse permission.",
)
_SYNTHETIC_ID = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,250}\Z")
_TEXT_LIMIT = 1024
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
MANIFEST_SCHEMA = Path(__file__).resolve().parents[3] / "schemas" / "release-manifest.schema.json"


class SnapshotError(ValueError):
    """Rejected build input or output; untrusted values are never echoed."""


def canonical_bytes(value: object) -> bytes:
    """Encode a parsed JSON value with one fixed, value-preserving form.

    Keys are sorted, separators are compact, text stays exact UTF-8 (no
    Unicode normalization) and the output ends with one LF. Non-integer
    numbers are rejected: callers must carry decimals as explicit strings so
    that encoding never rounds or reformats a significant value.
    """
    if not _reject_inexact(value):
        raise SnapshotError("Value has no canonical JSON form")
    try:
        text = json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        text = None
    if text is None:
        raise SnapshotError("Value has no canonical JSON form")
    return text.encode("utf-8") + b"\n"


def _reject_inexact(value: object) -> bool:
    """Raise on inexact or unsupported values; return False on a cycle.

    A container that is its own ancestor has no finite JSON form. The walk
    tracks the open path so that it stops instead of looping forever; a
    container shared by two branches (not a cycle) is still accepted.
    """
    pending: list[tuple[object, bool]] = [(value, False)]
    path: set[int] = set()
    while pending:
        item, leaving = pending.pop()
        if leaving:
            path.discard(id(item))
            continue
        kind = type(item)
        if kind is dict or kind is list:
            if id(item) in path:
                return False
            path.add(id(item))
            pending.append((item, True))
        if kind is dict:
            if any(type(key) is not str for key in item):
                raise SnapshotError("Object keys must be text")
            pending.extend((child, False) for child in item.values())
        elif kind is list:
            pending.extend((child, False) for child in item)
        elif kind is Decimal or kind is float:
            raise SnapshotError("Use integers or explicit decimal strings")
        elif kind not in (str, int, bool) and item is not None:
            raise SnapshotError("Unsupported JSON value type")
    return True


# Fixed gzip member header: deflate, no flags, mtime 0, max compression, OS
# "unknown". Python's gzip module writes a different OS byte in 3.12 and
# 3.13, so the header is not delegated to it.
_GZIP_HEADER = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff"


def deterministic_gzip(data: bytes) -> bytes:
    """Return one gzip member whose header does not depend on the platform.

    The deflate stream comes from the runtime zlib at level 9. Another deflate
    implementation (for example zlib-ng) can emit different bytes: that case
    is a known gap, and the manifest also binds the uncompressed catalog.
    """
    compressor = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY)
    body = compressor.compress(data) + compressor.flush()
    trailer = struct.pack("<II", zlib.crc32(data) & 0xFFFFFFFF, len(data) & 0xFFFFFFFF)
    return _GZIP_HEADER + body + trailer


def _decompress_bounded(data: bytes, max_bytes: int) -> bytes | None:
    """Decompress a gzip payload up to max_bytes, or return None on error or overflow."""
    if max_bytes < 0 or not data:
        return None
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            expanded = stream.read(max_bytes + 1)
    except (OSError, EOFError, ValueError, zlib.error):
        return None
    if len(expanded) > max_bytes:
        return None
    return expanded


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _identifier(value: object) -> str:
    if type(value) is not str or not _SYNTHETIC_ID.fullmatch(value):
        raise SnapshotError("Expected a synthetic urn:pya:synthetic: identifier")
    return value


def _revision(value: object) -> int:
    if type(value) is not int or not 1 <= value <= 2**31 - 1:
        raise SnapshotError("Expected a positive integer revision")
    return value


def _text(value: object) -> str:
    if type(value) is not str or not value or len(value) > _TEXT_LIMIT:
        raise SnapshotError("Expected bounded nonempty text")
    return value


def _exact_keys(value: object, required: set[str]) -> dict:
    if type(value) is not dict or set(value) != required:
        raise SnapshotError("Unexpected or missing fields")
    return value


def _component_revisions(value: object) -> dict:
    components = _exact_keys(value, set(COMPONENTS))
    result = {}
    seen = set()
    for name in COMPONENTS:
        item = _exact_keys(components[name], {"id", "revision"})
        identity = _identifier(item["id"])
        if identity in seen:
            raise SnapshotError("Each component needs its own revision identity")
        seen.add(identity)
        result[name] = {"id": identity, "revision": _revision(item["revision"])}
    return result


def _schema_versions(value: object) -> dict:
    if type(value) is not dict or not 1 <= len(value) <= 32:
        raise SnapshotError("Expected bounded schema versions")
    return {_text(key): _text(item) for key, item in value.items()}


def _decisions(value: object) -> tuple[dict, list[str], int]:
    if type(value) is not list or not 1 <= len(value) <= MAX_DECISIONS:
        raise SnapshotError("Expected a bounded decision list")
    accepted: dict[tuple[str, int], str] = {}
    candidates: set[tuple[str, int]] = set()
    decision_ids: set[str] = set()
    excluded = 0
    for raw in value:
        item = _exact_keys(raw, {"id", "record_id", "revision", "outcome"})
        identity = _identifier(item["id"])
        candidate = (_identifier(item["record_id"]), _revision(item["revision"]))
        if identity in decision_ids:
            raise SnapshotError("Duplicate decision identity")
        if candidate in candidates:
            raise SnapshotError("A candidate revision has more than one decision")
        decision_ids.add(identity)
        candidates.add(candidate)
        if item["outcome"] not in OUTCOMES:
            raise SnapshotError("Unknown decision outcome")
        if item["outcome"] == "accepted":
            accepted[candidate] = identity
        else:
            excluded += 1
    return accepted, sorted(accepted.values()), excluded


def _records(value: object) -> list[dict]:
    """Validate and canonicalize records shared by source sets and built catalogs."""
    if type(value) is not list or not 1 <= len(value) <= MAX_RECORDS:
        raise SnapshotError("Expected a bounded record list")
    by_id: dict[str, dict] = {}
    required = {"id", "revision", "provenance", "rights_projection_ref",
                "notices", "payload"}
    for raw in value:
        item = _exact_keys(raw, required)
        identity = _identifier(item["id"])
        _revision(item["revision"])
        if identity in by_id:
            raise SnapshotError("A record identity appears more than once")
        provenance = item["provenance"]
        if type(provenance) is not list or not provenance:
            raise SnapshotError("Record provenance is missing")
        if len(set(_identifier(ref) for ref in provenance)) != len(provenance):
            raise SnapshotError("Duplicate provenance reference")
        _identifier(item["rights_projection_ref"])
        notices = item["notices"]
        if type(notices) is not list or len(notices) > 64:
            raise SnapshotError("Expected a bounded notice list")
        for notice in notices:
            _text(notice)
        if type(item["payload"]) is not dict:
            raise SnapshotError("Record payload must be an object")
        # Provenance is a set of references; notices keep their given order.
        by_id[identity] = dict(item, provenance=sorted(provenance))
    return [by_id[key] for key in sorted(by_id)]


def build_snapshot(source: bytes) -> dict[str, bytes]:
    """Return byte-stable outputs for one synthetic source set.

    Input bytes are untrusted. The same input bytes, or any input with the
    same values in another list order or JSON layout, produce identical outputs
    for this BUILD_VERSION. Notice order is kept because it can be significant. The
    result is a mapping of output name to bytes; nothing is written anywhere.
    """
    if type(source) is not bytes:
        raise SnapshotError("Source set must be bytes")
    try:
        parsed = parse_untrusted_json(source, max_bytes=MAX_SOURCE_BYTES,
                                      max_nodes=MAX_NODES)
    except UnsafeJSONError:
        parsed = None
    if parsed is None:
        raise SnapshotError("Source set is not bounded exact JSON")
    if not _reject_inexact(parsed):
        raise SnapshotError("Source set is not bounded exact JSON")
    data = _exact_keys(parsed, {
        "schema_version", "synthetic", "source_set_id", "parent_release",
        "component_revisions", "schema_versions", "decisions", "records"})
    if data["schema_version"] != SOURCE_SCHEMA_VERSION:
        raise SnapshotError("Unsupported source set version")
    if data["synthetic"] is not True:
        raise SnapshotError("Only synthetic source sets can be built")
    source_set_id = _identifier(data["source_set_id"])
    parent = data["parent_release"]
    if parent is not None:
        _identifier(parent)
    components = _component_revisions(data["component_revisions"])
    schema_versions = _schema_versions(data["schema_versions"])
    accepted, decision_ids, excluded = _decisions(data["decisions"])
    records = _records(data["records"])
    if any((r["id"], r["revision"]) not in accepted for r in records):
        raise SnapshotError("Record revision lacks an accepted decision")
    if len(records) != len(accepted):
        raise SnapshotError("An accepted decision has no matching record")
    # The source digest covers the normalized set, so list order is not significant.
    normalized_source = dict(
        data, records=records,
        decisions=sorted(data["decisions"], key=lambda item: item["id"]))

    catalog = canonical_bytes({"schema_version": CATALOG_SCHEMA_VERSION,
                               "synthetic": True, "records": records})
    record_hashes = [_sha256(canonical_bytes(record)) for record in records]
    index = canonical_bytes({
        "schema_version": INDEX_SCHEMA_VERSION, "synthetic": True,
        "entries": [{"id": r["id"], "revision": r["revision"], "sha256": h}
                    for r, h in zip(records, record_hashes)]})
    compressed = deterministic_gzip(catalog)
    outputs = {"catalog.json": catalog, "catalog.json.gz": compressed,
               "index.json": index}
    manifest = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "synthetic": True,
        "publication_eligible": False,
        "signature": None,
        "build": {"builder": BUILDER, "version": BUILD_VERSION,
                  "canonical_encoding": CANONICAL_ENCODING,
                  "compression": COMPRESSION},
        "source_set": {"id": source_set_id, "sha256": _sha256(canonical_bytes(normalized_source))},
        "parent_release": parent,
        "component_revisions": components,
        "schema_versions": schema_versions,
        "included_decision_ids": decision_ids,
        "excluded_candidate_count": excluded,
        "records": [{"id": r["id"], "revision": r["revision"], "sha256": h,
                     "provenance": r["provenance"],
                     "rights_projection_ref": r["rights_projection_ref"],
                     "notices": list(r["notices"])}
                    for r, h in zip(records, record_hashes)],
        "outputs": [{"name": name, "bytes": len(body), "sha256": _sha256(body)}
                    for name, body in sorted(outputs.items())],
        "limitations": list(LIMITATIONS),
    }
    outputs["manifest.json"] = canonical_bytes(manifest)
    return outputs


def verify_snapshot(outputs: dict[str, bytes], *, expected_manifest_sha256: str) -> dict:
    """Check output bytes against a manifest digest from a trusted caller.

    A digest recomputed from the same untrusted outputs proves only internal
    consistency. This is integrity checking, not signature verification.
    The manifest records and index.json must agree exactly with the records
    in catalog.json. The source-set digest, decision ids and excluded count
    describe the source set, which is not among the outputs, so they are
    checked only through the trusted manifest digest.
    """
    if type(expected_manifest_sha256) is not str or not _DIGEST.fullmatch(
            expected_manifest_sha256):
        raise SnapshotError("Expected a lowercase SHA-256 digest")
    if type(outputs) is not dict or set(outputs) != set(OUTPUT_NAMES):
        raise SnapshotError("Unexpected or missing snapshot outputs")
    if any(type(body) is not bytes for body in outputs.values()):
        raise SnapshotError("Snapshot outputs must be bytes")
    if _sha256(outputs["manifest.json"]) != expected_manifest_sha256:
        raise SnapshotError("Manifest differs from the trusted digest")
    try:
        manifest = parse_untrusted_json(outputs["manifest.json"],
                                        max_bytes=MAX_SOURCE_BYTES, max_nodes=MAX_NODES)
    except UnsafeJSONError:
        manifest = None
    schema = json.loads(MANIFEST_SCHEMA.read_text(encoding="utf-8"))
    if manifest is None or not Draft202012Validator(schema).is_valid(manifest):
        raise SnapshotError("Manifest is not a valid synthetic snapshot manifest")
    listed = {entry["name"]: entry for entry in manifest["outputs"]}
    if set(listed) | {"manifest.json"} != set(OUTPUT_NAMES):
        raise SnapshotError("Manifest output list is incomplete")
    for name, entry in listed.items():
        body = outputs[name]
        if len(body) != entry["bytes"] or _sha256(body) != entry["sha256"]:
            raise SnapshotError("Output bytes differ from the manifest")
    catalog = outputs["catalog.json"]
    if len(catalog) > MAX_SOURCE_BYTES:
        raise SnapshotError("Catalog is not a canonical synthetic catalog")
    expanded = _decompress_bounded(outputs["catalog.json.gz"], len(catalog))
    if expanded != catalog:
        raise SnapshotError("Compressed projection differs from the catalog")
    records = _catalog_records(catalog)
    record_hashes = [_sha256(canonical_bytes(record)) for record in records]
    expected_records = [
        {"id": r["id"], "revision": r["revision"], "sha256": h,
         "provenance": r["provenance"],
         "rights_projection_ref": r["rights_projection_ref"],
         "notices": r["notices"]}
        for r, h in zip(records, record_hashes)]
    if manifest["records"] != expected_records:
        raise SnapshotError("Manifest records differ from the catalog")
    expected_index = canonical_bytes({
        "schema_version": INDEX_SCHEMA_VERSION, "synthetic": True,
        "entries": [{"id": r["id"], "revision": r["revision"], "sha256": h}
                    for r, h in zip(records, record_hashes)]})
    if outputs["index.json"] != expected_index:
        raise SnapshotError("Index differs from the catalog")
    return manifest


def _catalog_records(body: bytes) -> list[dict]:
    """Return the records of a canonical synthetic catalog, or refuse it."""
    try:
        catalog = parse_untrusted_json(body, max_bytes=MAX_SOURCE_BYTES,
                                       max_nodes=MAX_NODES)
    except UnsafeJSONError:
        catalog = None
    if (type(catalog) is not dict
            or set(catalog) != {"schema_version", "synthetic", "records"}
            or catalog["schema_version"] != CATALOG_SCHEMA_VERSION
            or catalog["synthetic"] is not True):
        raise SnapshotError("Catalog is not a canonical synthetic catalog")
    records = _records(catalog["records"])
    if canonical_bytes(dict(catalog, records=records)) != body:
        raise SnapshotError("Catalog is not a canonical synthetic catalog")
    return records
