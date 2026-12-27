"""Kind-specific identity keys and opaque stable IDs (CP-05.01 draft).

Offline and synthetic only. This module performs no I/O, no matching beyond
exact key equality, no merge and no publication. Error results carry codes
and positions only, never caller values.

Rules:
- An opaque stable ID names one entity of one kind. Labels never identify.
- An identity key is a closed, kind-specific set of components. Two records
  with the same kind and the same components are the same entity.
- Components that point to another entity use its stable ID, so a label
  change never rewrites a key or a historical reference.
- Exact release kinds need a pinned version. Floating names are rejected.
- Values are checked, not cleaned. The module does not trim, case-fold or
  Unicode-normalize a value, because that can change meaning.
"""
from __future__ import annotations

import copy
import json
import re
import unicodedata

SCHEMA_VERSION = "entity-identity-draft-0.1.0"
KEY_ENCODING = "pya-identity-key-draft-0"
MAX_IDENTITIES = 4096
MAX_LABELS = 32
MAX_TEXT = 128

_SYNTHETIC_ID = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,127}\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_REGION = re.compile(r"[a-z0-9][a-z0-9-]{0,63}\Z")
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,127}\Z")
_RANGE_CHARS = frozenset("*^~<>|=,")
_FLOATING_WORDS = (
    "latest", "stable", "current", "default", "main", "master", "head",
    "nightly", "newest", "next", "edge", "any",
)
_FLOATING_TAGS = frozenset((*_FLOATING_WORDS, "x", "*"))
_FLOATING_SUFFIXES = tuple(
    f"{sep}{tag}"
    for tag in (*_FLOATING_WORDS, "x")
    for sep in ("-", ":", "@", "/")
) + (".x",)

# Component types: "text", "pinned", "route", "region", "sha256", or the
# entity kind that a reference component must point to.
IDENTITY_KINDS = {
    "organization": {"org_ref": "text"},
    "model_family": {"publisher_id": "organization", "family_ref": "text"},
    "model_release": {"family_id": "model_family", "version": "pinned"},
    "model_artifact": {"sha256": "sha256"},
    "provider": {"organization_id": "organization"},
    "provider_offering": {"provider_id": "provider", "release_id": "model_release",
                          "route": "route", "region": "region"},
    "hardware": {"vendor_id": "organization", "sku": "text"},
    "dataset": {"publisher_id": "organization", "dataset_ref": "text"},
    "dataset_release": {"dataset_id": "dataset", "version": "pinned"},
    "dataset_split": {"dataset_release_id": "dataset_release", "split": "text"},
    "paper": {"registry_id": "organization", "paper_ref": "text", "revision": "pinned"},
    "tool": {"publisher_id": "organization", "product_ref": "text"},
    "application": {"publisher_id": "organization", "product_ref": "text"},
}
_RECORD_FIELDS = {"schema_version", "synthetic", "id", "entity_kind", "identity_key",
                  "labels", "lifecycle"}
_LIFECYCLE_STATES = frozenset({"active", "retired"})


class IdentityError(ValueError):
    """Invalid identity input. The message is a code, never a caller value."""


def _text(value) -> bool:
    if type(value) is not str or not 1 <= len(value) <= MAX_TEXT:
        return False
    if value != value.strip() or any(ord(c) < 32 or 0x7F <= ord(c) <= 0x9F for c in value):
        return False
    try:
        value.encode("utf-8", errors="strict")
        return unicodedata.is_normalized("NFC", value)
    except (TypeError, ValueError, UnicodeEncodeError):
        return False


def _token(value) -> bool:
    return _text(value) and not any(c.isspace() for c in value)


def is_floating(value: str) -> bool:
    """True for a name that can move to a different release over time."""
    lowered = value.lower()
    return (lowered in _FLOATING_TAGS or any(c in _RANGE_CHARS for c in value)
            or lowered.endswith(_FLOATING_SUFFIXES)
            # "1.x.0" and "1.0.x-beta" are npm ranges, "1.+" is a Gradle range.
            or re.search(r"\d\.(?:x[.-]|\+\Z)", lowered) is not None)


def _component_error(kind_of_value: str, value) -> str | None:
    if kind_of_value == "text":
        return None if _text(value) else "component_type"
    if kind_of_value in ("pinned", "route"):
        if not _token(value):
            return "component_type"
        if is_floating(value):
            return "unpinned_version" if kind_of_value == "pinned" else "floating_route"
        return None
    if kind_of_value == "region":
        return None if type(value) is str and _REGION.fullmatch(value) else "component_type"
    if kind_of_value == "sha256":
        return None if type(value) is str and _SHA256.fullmatch(value) else "component_type"
    # A reference to another entity: only a stable ID is accepted here.
    return None if type(value) is str and _SYNTHETIC_ID.fullmatch(value) else "reference_format"


def _key_errors(kind, key) -> list[str]:
    spec = IDENTITY_KINDS.get(kind) if type(kind) is str else None
    if spec is None:
        return ["unknown_kind"]
    if type(key) is not dict or set(key) != set(spec):
        return ["key_fields"]
    errors = []
    for name, kind_of_value in spec.items():
        error = _component_error(kind_of_value, key[name])
        if error and error not in errors:
            errors.append(error)
    return errors


def canonical_key(kind: str, key: dict) -> str:
    """Return the exact canonical key text for a kind and its components.

    The kind is part of the key, so a family, a release, an artifact and an
    offering can never share one key.
    """
    errors = _key_errors(kind, key)
    if errors:
        raise IdentityError(errors[0])
    pairs = [[name, key[name]] for name in sorted(key)]
    return json.dumps([KEY_ENCODING, kind, pairs], ensure_ascii=False, separators=(",", ":"))


def _label_errors(labels, stable_id) -> list[str]:
    if (type(labels) is not dict or set(labels) != {"display_name", "slugs", "aliases"}
            or not _text(labels["display_name"])
            or type(labels["slugs"]) is not list or type(labels["aliases"]) is not list
            or len(labels["slugs"]) > MAX_LABELS or len(labels["aliases"]) > MAX_LABELS):
        return ["label_format"]
    if not all(type(s) is str and _SLUG.fullmatch(s) for s in labels["slugs"]):
        return ["label_format"]
    if not all(_text(a) for a in labels["aliases"]):
        return ["label_format"]
    if len(set(labels["slugs"])) != len(labels["slugs"]) or len(set(labels["aliases"])) != len(labels["aliases"]):
        return ["label_format"]
    every = [labels["display_name"], *labels["slugs"], *labels["aliases"]]
    if any(v.startswith("urn:") or v == stable_id for v in every):
        return ["label_is_identity"]
    return []


def validate_identity(record) -> list[str]:
    """Return error codes for one identity record; an empty list means valid."""
    if type(record) is not dict or set(record) != _RECORD_FIELDS:
        return ["record_fields"]
    errors = []
    if record["schema_version"] != SCHEMA_VERSION:
        errors.append("schema_version")
    if record["synthetic"] is not True:
        errors.append("synthetic_marker")
    stable_id = record["id"]
    if type(stable_id) is not str or not _SYNTHETIC_ID.fullmatch(stable_id):
        errors.append("id_format")
    errors.extend(_key_errors(record["entity_kind"], record["identity_key"]))
    spec = IDENTITY_KINDS.get(record["entity_kind"]) if type(record["entity_kind"]) is str else None
    if (spec is not None and type(stable_id) is str and type(record["identity_key"]) is dict
            and any(kind_of_value in IDENTITY_KINDS and record["identity_key"].get(name) == stable_id
                    for name, kind_of_value in spec.items())):
        errors.append("self_reference")
    errors.extend(_label_errors(record["labels"], stable_id))
    lifecycle = record["lifecycle"]
    if type(lifecycle) is not dict or set(lifecycle) != {"state"} \
            or type(lifecycle["state"]) is not str or lifecycle["state"] not in _LIFECYCLE_STATES:
        errors.append("lifecycle")
    return errors


def check_registry(records) -> list[tuple[int, str]]:
    """Check a collection: one ID per entity, one entity per key, exact references.

    Returns (position, code) pairs. Exact key equality is the only match rule;
    candidate generation and merges belong to CP-05.02.
    """
    if type(records) is not list or len(records) > MAX_IDENTITIES:
        return [(-1, "collection_format")]
    errors = []
    for i, record in enumerate(records):
        errors.extend((i, code) for code in validate_identity(record))
    if errors:
        return errors  # Do not run collection rules on malformed records.
    kinds, keys = {}, {}
    for i, record in enumerate(records):
        if record["id"] in kinds:
            errors.append((i, "duplicate_id"))
        else:
            kinds[record["id"]] = record["entity_kind"]
        key = canonical_key(record["entity_kind"], record["identity_key"])
        if key in keys:
            errors.append((i, "duplicate_key"))
        else:
            keys[key] = i
    for i, record in enumerate(records):
        spec = IDENTITY_KINDS[record["entity_kind"]]
        for name, kind_of_value in spec.items():
            if kind_of_value not in IDENTITY_KINDS:
                continue
            target = record["identity_key"][name]
            if target not in kinds:
                errors.append((i, "dangling_reference"))
            elif kinds[target] != kind_of_value:
                errors.append((i, "wrong_kind_reference"))
    return errors


def _checked(records) -> list[dict]:
    """Return the records, or raise the first code from check_registry."""
    errors = check_registry(records)
    if errors:
        raise IdentityError(errors[0][1])
    return records


def resolve(records, stable_id: str) -> dict:
    """Return the record for an exact stable ID. Labels are never resolved."""
    for record in _checked(records):
        if record["id"] == stable_id:
            return record
    raise IdentityError("not_found")


def candidates_for_label(records, label: str) -> list[str]:
    """Return every stable ID whose labels include the text, sorted.

    A label can match several entities (for example the same product name
    from two vendors). The caller must choose by stable ID; this never picks one.
    """
    return sorted(r["id"] for r in _checked(records)
                  if label == r["labels"]["display_name"] or label in r["labels"]["slugs"]
                  or label in r["labels"]["aliases"])


def relabel(record: dict, display_name: str, *, slugs=None) -> dict:
    """Return a renamed copy. The stable ID and identity key do not change.

    Replaced display names are retained in ``aliases`` across renames without
    duplication so old text still finds the entity. If the new ``display_name``
    was previously in ``aliases``, it is removed from ``aliases``. The input
    record is not modified.
    """
    errors = validate_identity(record)
    if errors:
        raise IdentityError(errors[0])
    if slugs is not None and type(slugs) is not list:
        raise IdentityError("label_format")
    renamed = copy.deepcopy(record)
    labels = renamed["labels"]
    previous = labels["display_name"]
    if previous != display_name and previous not in labels["aliases"]:
        labels["aliases"].append(previous)
    labels["display_name"] = display_name
    if display_name in labels["aliases"]:
        labels["aliases"].remove(display_name)
    if slugs is not None:
        labels["slugs"] = list(slugs)
    errors = validate_identity(renamed)
    if errors:
        raise IdentityError(errors[0])
    return renamed
