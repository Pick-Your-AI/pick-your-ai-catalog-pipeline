"""CP-02.04 relationship and taxonomy projection checks (synthetic only).

Offline. No network, no retrieval, no publication. These checks do not certify
that any relation or classification is true. A synthetic input never satisfies
a production request.

Rules:
- A compatible_with or suitable_for relation needs a known direction and
  evidence. Support level ``observed`` needs evidence. ``reviewed`` needs a
  review reference. A review reference alone is not evidence of a reviewer:
  it is only a pointer, and this code does not verify it.
- Facet dimensions stay separate. A term id never depends on a label.
- A geography term or a regulated-use term needs ``explicit_evidence`` for each
  assignment. A generic tag never implies a region or a regulated use.
- Counts use canonical entities, so a duplicate is counted once per term.
- A missing translation stays unknown. It is never filled from another language.
"""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMAS = Path(__file__).resolve().parents[2] / "schemas"
NEEDS_EVIDENCE_RELATIONS = frozenset({"compatible_with", "suitable_for"})


class RelationshipError(ValueError):
    pass


class TaxonomyError(ValueError):
    pass


def _valid(instance, name):
    schema = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    return Draft202012Validator(schema).is_valid(instance)


def _nonblank(value):
    return type(value) is str and bool(value.strip())


def _has_evidence(refs):
    return bool(refs) and all(_nonblank(ref) for ref in refs)


def relationship_errors(edge):
    """Fixed-text errors for one relationship; an empty list means usable."""
    if not _valid(edge, "relationship.schema.json"):
        return ["relationship_schema_invalid"]
    errors = []
    if edge["source_id"] == edge["target_id"]:
        errors.append("self_relation")
    if edge["relation"] in NEEDS_EVIDENCE_RELATIONS:
        if edge["direction"] == "unknown":
            errors.append("direction_required")
        if not _has_evidence(edge["evidence_refs"]):
            errors.append("evidence_required")
    if edge["support"] == "observed" and not _has_evidence(edge["evidence_refs"]):
        errors.append("observed_without_evidence")
    if edge["support"] == "reviewed" and not _nonblank(edge["review_ref"]):
        errors.append("reviewed_without_review_ref")
    if edge["support"] != "reviewed" and edge["review_ref"] is not None:
        errors.append("review_ref_without_reviewed_support")
    for name, key in (("version_constraint", "source_versions"), ("region_constraint", "regions")):
        block = edge[name]
        listed = block["status"] == "listed"
        values = block[key] + (block["target_versions"] if name == "version_constraint" else [])
        if listed != bool(values):
            errors.append(f"{name}_inconsistent")
    return errors


def taxonomy_errors(doc):
    """Fixed-text errors for a taxonomy document; an empty list means usable."""
    if not _valid(doc, "taxonomy.schema.json"):
        return ["taxonomy_schema_invalid"]
    errors = []
    ents = {e["id"]: e for e in doc["entities"]}
    if len(ents) != len(doc["entities"]):
        errors.append("duplicate_entity")
    for e in doc["entities"]:
        if e["duplicate_of"] is not None and e["duplicate_of"] not in ents:
            errors.append("duplicate_of_unknown_entity")
    for e in doc["entities"]:
        seen, cur = set(), e["id"]
        while ents.get(cur, {}).get("duplicate_of") and cur not in seen:
            seen.add(cur)
            cur = ents[cur]["duplicate_of"]
        if cur in seen:
            errors.append("duplicate_cycle")
    terms = {t["id"]: t for t in doc["terms"]}
    if len(terms) != len(doc["terms"]):
        errors.append("duplicate_term")
    pairs = set()
    for a in doc["assignments"]:
        term = terms.get(a["term_id"])
        if a["entity_id"] not in ents:
            errors.append("assignment_unknown_entity")
        if term is None:
            errors.append("assignment_unknown_term")
            continue
        if (a["entity_id"], a["term_id"]) in pairs:
            errors.append("duplicate_assignment")
        pairs.add((a["entity_id"], a["term_id"]))
        if a["basis"] == "explicit_evidence" and not _has_evidence(a["evidence_refs"]):
            errors.append("explicit_basis_without_evidence")
        if (term["dimension"] == "geography" or term["regulated_use"]) and a["basis"] != "explicit_evidence":
            errors.append("regional_or_regulated_claim_from_generic_tag")
    return errors


def _root(ents, entity_id):
    seen = set()
    while ents[entity_id] is not None and entity_id not in seen:
        seen.add(entity_id)
        entity_id = ents[entity_id]
    return entity_id


def facet_counts(doc):
    """Return {term_id: count of distinct canonical entities}. Refuses invalid input."""
    if taxonomy_errors(doc):
        raise TaxonomyError("taxonomy_invalid")
    ents = {e["id"]: e["duplicate_of"] for e in doc["entities"]}
    found = {}
    for a in doc["assignments"]:
        found.setdefault(a["term_id"], set()).add(_root(ents, a["entity_id"]))
    return {t["id"]: len(found.get(t["id"], ())) for t in doc["terms"]}


def project(doc, locale):
    """Return term rows for one locale. Ids never change; a missing label stays unknown."""
    if type(locale) is not str or not locale:
        raise TaxonomyError("locale_invalid")
    if taxonomy_errors(doc):
        raise TaxonomyError("taxonomy_invalid")
    rows = []
    for t in doc["terms"]:
        label = t["labels"].get(locale)
        available = _nonblank(label)
        rows.append({"id": t["id"], "dimension": t["dimension"],
                     "label": label if available else None,
                     "label_status": "available" if available else "unknown"})
    return rows
