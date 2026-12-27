"""CP-03.01 deny-by-default source-and-use decision evaluator (synthetic only).

The evaluator answers one question: does the registry hold exactly one active,
in-date decision that permits this operation, for this product, for every
requested field and for every source that contributes to that field?

Any other case is a denial: missing, unknown, denied, conditional, revoked,
superseded, withdrawn, expired, not yet effective, wrong product, conflicting,
excluded, or based only on public availability or an upstream code license.
An invalid registry or request denies everything.

Reasons are fixed codes with field indexes. They never echo caller text.
This module performs no network access, retrieval or publication. The registry
is synthetic only, so every production request is denied.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import unicodedata

from jsonschema import Draft202012Validator

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schemas" / "source-use-decision.schema.json"

OPERATIONS = (
    "retrieve", "store", "internal_use", "commercial_display", "cache", "export", "redistribute",
)

# A permit needs a basis that can carry permission. Public availability and an
# upstream code license cannot clear content (accepted boundary D-003).
CLEARING_BASES = frozenset({"written_terms", "written_permission", "owner_decision"})

# Built-in standing exclusion from the research publication-eligibility handoff
# (docs/RESEARCH_HANDOFFS.md): current GPUs.io retrieval, display and export are
# excluded. The evaluator denies every operation for this source identity; the
# other operations are a conservative extension, not handoff text. A
# registry cannot remove it; only a reviewed code change after an accepted
# superseding decision can.
BUILT_IN_EXCLUDED_SOURCES = frozenset({"urn:pya:source:gpus-io"})

SYNTHETIC_PREFIX = "urn:pya:synthetic:"

# Same strict UTC form as the schema "timestamp" pattern. ``$(?![\s\S])``
# stops a trailing newline from matching.
_STRICT_UTC = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$(?![\s\S])")

_REQUEST_KEYS = {"product_id", "operation", "as_of", "production", "fields"}
_FIELD_KEYS = {"path", "sources"}
_SOURCE_KEYS = {"source_id", "material_id"}


@dataclass(frozen=True)
class Verdict:
    """Result of one evaluation. ``allowed`` is False unless every check passed."""

    allowed: bool
    reasons: tuple = ()
    decision_refs: tuple = ()
    notice_ids: tuple = field(default=())


def _deny(*reasons):
    return Verdict(False, tuple(reasons))


def _plain(value):
    """Copy to plain JSON types; reject NaN, subclasses' custom behaviour, cycles."""
    return json.loads(json.dumps(value, allow_nan=False))


def _parse_time(value):
    if type(value) is not str or not _STRICT_UTC.match(value):
        raise ValueError("timestamp")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    if parsed.tzinfo is None:
        raise ValueError("timestamp")
    return parsed.astimezone(timezone.utc)


def _is_synthetic(decision):
    return (
        decision["synthetic"] is not False
        or decision["id"].startswith(SYNTHETIC_PREFIX)
        or decision["product_id"].startswith(SYNTHETIC_PREFIX)
        or decision["source"]["source_id"].startswith(SYNTHETIC_PREFIX)
        or any(m.startswith(SYNTHETIC_PREFIX) for m in decision["source"]["material_ids"])
    )


def load_schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _build_validator():
    schema = load_schema()
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


# Loaded and checked once at import. A broken schema fails the import (closed).
_VALIDATOR = _build_validator()


def _bad_text(value):
    """True for text with a control, format or unassigned character, or edge whitespace."""
    if value != value.strip():
        return True
    return any(unicodedata.category(char)[0] in ("C", "Z") and char != " " for char in value)


def registry_errors(registry):
    """Return fixed-text structural errors; an empty list means usable input."""
    try:
        registry = _plain(registry)
    except (TypeError, ValueError, RecursionError):
        return ["registry is not plain JSON"]
    if not _VALIDATOR.is_valid(registry):
        return ["registry does not match schemas/source-use-decision.schema.json"]
    errors = []
    seen = set()
    status_by_key = {}
    active_ids = set()
    for decision in registry["decisions"]:
        key = (decision["id"], decision["revision"])
        if key in seen:
            errors.append("duplicate decision id and revision")
        seen.add(key)
        # The schema type "integer" also accepts 2.0, which would end up in decision_refs.
        if type(decision["revision"]) is not int:
            errors.append("revision is not an integer")
        status_by_key[key] = decision["status"]
        if decision["status"] == "active":
            if decision["id"] in active_ids:
                errors.append("two active revisions of one decision id")
            active_ids.add(decision["id"])
        ops = [entry["operation"] for entry in decision["operations"]]
        if len(ops) != len(set(ops)):
            errors.append("duplicate operation in one decision")
        for name in ("conditions", "notices", "exclusions"):
            ids = [entry["id"] for entry in decision[name]]
            if len(ids) != len(set(ids)):
                errors.append(f"duplicate {name} id in one decision")
        condition_ids = {entry["id"] for entry in decision["conditions"]}
        notice_ids = {entry["id"] for entry in decision["notices"]}
        for entry in decision["operations"]:
            if not set(entry["condition_ids"]) <= condition_ids:
                errors.append("operation refers to an unknown condition id")
            if not set(entry["notice_ids"]) <= notice_ids:
                errors.append("operation refers to an unknown notice id")
        try:
            start = _parse_time(decision["effective_from"])
            _parse_time(decision["source"]["terms_accessed_at"])
            if decision["expiry"]["kind"] == "fixed":
                if _parse_time(decision["expiry"]["expires_at"]) <= start:
                    errors.append("decision expires before it is effective")
        except ValueError:
            errors.append("invalid timestamp")
        if (registry["synthetic"] is True
                or registry["registry_id"].startswith(SYNTHETIC_PREFIX)) and (
                decision["synthetic"] is not True
                or not decision["id"].startswith(SYNTHETIC_PREFIX)):
            errors.append("synthetic registry holds a decision not marked synthetic")
    ordered = sorted(registry["decisions"], key=lambda item: (item["id"], item["revision"]))
    for earlier, later in zip(ordered, ordered[1:]):
        if later["id"] == earlier["id"] and later.get("supersedes") != {
                "id": earlier["id"], "revision": earlier["revision"]}:
            errors.append("revision does not supersede the one before it")
    for decision in registry["decisions"]:
        link = decision.get("supersedes")
        if link is None:
            continue
        target = (link["id"], link["revision"])
        if target not in status_by_key:
            errors.append("supersedes refers to an unknown decision revision")
            continue
        if link["id"] == decision["id"] and link["revision"] >= decision["revision"]:
            errors.append("supersedes revision is not lower than the record revision")
        if status_by_key[target] != "superseded":
            errors.append("superseded revision does not have status superseded")
    return errors


def _request_errors(request):
    if type(request) is not dict or set(request) != _REQUEST_KEYS:
        return ["request_shape_invalid"]
    if type(request["production"]) is not bool:
        return ["request_shape_invalid"]
    if type(request["operation"]) is not str or request["operation"] not in OPERATIONS:
        return ["operation_unknown"]
    if type(request["product_id"]) is not str or not request["product_id"]:
        return ["request_shape_invalid"]
    try:
        _parse_time(request["as_of"])
    except ValueError:
        return ["request_time_invalid"]
    fields = request["fields"]
    if type(fields) is not list or not fields:
        return ["no_fields_requested"]
    paths = []
    for item in fields:
        if type(item) is not dict or set(item) != _FIELD_KEYS or type(item["path"]) is not str:
            return ["request_shape_invalid"]
        if type(item["sources"]) is not list:
            return ["request_shape_invalid"]
        for source in item["sources"]:
            if (type(source) is not dict or set(source) != _SOURCE_KEYS
                    or type(source["source_id"]) is not str or type(source["material_id"]) is not str):
                return ["request_shape_invalid"]
            if _bad_text(source["source_id"]) or _bad_text(source["material_id"]):
                return ["request_text_invalid"]
        if _bad_text(item["path"]):
            return ["request_text_invalid"]
        paths.append(item["path"])
    if len(paths) != len(set(paths)):
        return ["duplicate_field_path"]
    return []


def _covers_field(decision, path, operation):
    for exclusion in decision["exclusions"]:
        if path in exclusion["field_paths"] and operation in exclusion["operations"]:
            return False
    return True


def _evaluate_source(registry, request, index, path, source, as_of):
    """Return (reasons, decision_ref, notice_ids) for one field/source pair."""
    operation = request["operation"]
    prefix = f"field[{index}]:"
    source_id, material_id = source["source_id"], source["material_id"]
    if source_id in BUILT_IN_EXCLUDED_SOURCES:
        return [prefix + "source_excluded_built_in"], None, ()
    for exclusion in registry["standing_exclusions"]:
        if exclusion["source_id"] == source_id and operation in exclusion["operations"]:
            return [prefix + "source_excluded_standing"], None, ()

    scoped = [d for d in registry["decisions"]
              if d["source"]["source_id"] == source_id
              and material_id in d["source"]["material_ids"]
              and path in d["field_paths"]
              and any(entry["operation"] == operation for entry in d["operations"])]
    if not scoped:
        return [prefix + "no_decision"], None, ()
    for_product = [d for d in scoped if d["product_id"] == request["product_id"]]
    if not for_product:
        return [prefix + "wrong_product"], None, ()
    active = [d for d in for_product if d["status"] == "active"]
    if not active:
        return [prefix + "no_active_decision"], None, ()
    if len(active) > 1:
        return [prefix + "conflicting_decisions"], None, ()
    decision = active[0]

    if request["production"] and _is_synthetic(decision):
        return [prefix + "synthetic_decision_in_production"], None, ()
    if as_of < _parse_time(decision["effective_from"]):
        return [prefix + "not_yet_effective"], None, ()
    if decision["expiry"]["kind"] == "fixed" and as_of >= _parse_time(decision["expiry"]["expires_at"]):
        return [prefix + "expired"], None, ()
    if decision["basis"] not in CLEARING_BASES:
        return [prefix + "basis_cannot_clear"], None, ()
    if not _covers_field(decision, path, operation):
        return [prefix + "field_excluded"], None, ()
    entry = next(e for e in decision["operations"] if e["operation"] == operation)
    if entry["decision"] != "permit":
        return [prefix + f"operation_{entry['decision']}"], None, ()
    if entry["condition_ids"]:
        # Conditions need an enforcement point (CP-03.02 / CP-03.03). Until one
        # exists, a conditional permit is a denial.
        return [prefix + "conditions_not_enforceable"], None, ()
    return [], (decision["id"], decision["revision"]), tuple(entry["notice_ids"])


def evaluate(registry, request):
    """Deny-by-default evaluation of one operation for one product and field set.

    ``request`` keys: product_id, operation, as_of (UTC ``...Z``), production
    (bool) and fields: a list of {path, sources: [{source_id, material_id}]}.
    Every source of every field must hold its own permit. One permissive source
    never clears a mixed-source field.
    """
    try:
        registry = _plain(registry)
        request = _plain(request)
    except (TypeError, ValueError, RecursionError):
        return _deny("input_not_plain_json")
    if registry_errors(registry):
        return _deny("registry_invalid")
    problems = _request_errors(request)
    if problems:
        return _deny(*problems)
    if request["production"] and (
        registry["synthetic"] is not False
        or registry["registry_id"].startswith(SYNTHETIC_PREFIX)
    ):
        return _deny("synthetic_registry_in_production")

    as_of = _parse_time(request["as_of"])
    reasons, refs, notices = [], set(), set()
    for index, item in enumerate(request["fields"]):
        if not item["sources"]:
            reasons.append(f"field[{index}]:no_source_provenance")
            continue
        seen_sources = set()
        for source in item["sources"]:
            key = (source["source_id"], source["material_id"])
            if key in seen_sources:
                reasons.append(f"field[{index}]:duplicate_source")
                continue
            seen_sources.add(key)
            found, ref, notice_ids = _evaluate_source(registry, request, index, item["path"], source, as_of)
            reasons.extend(found)
            if ref is not None:
                refs.add(ref)
                notices.update((ref[0], notice) for notice in notice_ids)
    if reasons:
        return Verdict(False, tuple(reasons))
    if request["production"]:
        # No registry of real decisions is accepted yet, so nothing can clear production.
        return _deny("production_not_supported")
    return Verdict(True, (), tuple(sorted(refs)), tuple(sorted(notices)))
