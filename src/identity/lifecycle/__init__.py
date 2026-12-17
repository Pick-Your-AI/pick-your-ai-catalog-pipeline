"""Synthetic, offline entity lifecycle and relationship rules for CP-05.04.

This module does not publish, delete or authorize anything. It checks a batch of
events against a small in-memory graph and either applies the whole batch or
rejects it and leaves the graph unchanged. Rejection messages are fixed text.
Event data, rights decisions and evidence are synthetic inputs, not accepted
truth. A tombstone keeps the reason an entity is unavailable and whether a
replacement is known, and it never exposes withdrawn content.
"""
from __future__ import annotations

import copy
from datetime import date
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schemas" / "entity-event.schema.json"
MAX_BATCH = 256
MAX_ENTITIES = 4096

# relation_type: (allowed from kinds, allowed to kinds, max outgoing per from entity, acyclic)
RELATION_RULES = {
    "release_of": ({"release"}, {"family"}, 1, True),
    "artifact_of": ({"artifact"}, {"release"}, 1, True),
    "offer_of": ({"offer"}, {"artifact", "release"}, 1, True),
    "offered_by": ({"offer"}, {"provider"}, 1, True),
    "benchmark_of": ({"benchmark"}, {"artifact", "release"}, None, True),
    "build_uses": ({"build"}, {"artifact", "release", "offer"}, None, True),
    "export_includes": ({"export"}, {"build", "release", "offer", "benchmark"}, None, True),
    "supersedes": ({"family", "release", "artifact", "offer"}, {"family", "release", "artifact", "offer"}, 1, True),
}

ALLOWED_TRANSITIONS = {
    "active": {"deprecated", "unavailable", "removed", "rights_withdrawn"},
    "deprecated": {"unavailable", "removed", "rights_withdrawn"},
    "unavailable": {"active", "removed", "rights_withdrawn"},
    "removed": {"rights_withdrawn"},
    "rights_withdrawn": set(),
}

ALLOWED_REASONS = {
    "active": {"restored", "correction"},
    "deprecated": {"superseded", "vendor_deprecation", "correction"},
    "unavailable": {"temporarily_unavailable", "correction"},
    "removed": {"superseded", "vendor_deprecation", "upstream_source_deleted", "correction"},
    "rights_withdrawn": {"rights_withdrawn", "correction"},
}
STATES_ALLOWING_REPLACEMENT = frozenset({"deprecated", "removed", "rights_withdrawn"})
AVAILABLE_REPLACEMENT_STATES = frozenset({"active", "deprecated"})
# Distinct effects per state. Internal history is never deleted.
EFFECTS = {
    "active": {"public_content": True, "public_history": True, "tombstone": False, "accepts_new_relations": True, "dependents": "none"},
    "deprecated": {"public_content": True, "public_history": True, "tombstone": False, "accepts_new_relations": False, "dependents": "flag_for_review"},
    "unavailable": {"public_content": False, "public_history": True, "tombstone": False, "accepts_new_relations": False, "dependents": "flag_for_review"},
    "removed": {"public_content": False, "public_history": True, "tombstone": True, "accepts_new_relations": False, "dependents": "block_until_reviewed"},
    # Rights withdrawal also hides public history. Internal retention then follows the rights decision.
    "rights_withdrawn": {"public_content": False, "public_history": False, "tombstone": True, "accepts_new_relations": False, "dependents": "block_until_reviewed"},
}


class LifecycleError(ValueError):
    """Fixed diagnostics only: never embed untrusted data or schema paths."""


def new_graph() -> dict:
    return {"entities": {}, "relations": {}, "events": []}


def _validator() -> Draft202012Validator:
    return Draft202012Validator(
        json.loads(_SCHEMA_PATH.read_text(encoding="utf-8")),
        format_checker=FormatChecker(),
    )


def _valid_date(value: str) -> None:
    try:
        date.fromisoformat(value)
    except ValueError:
        _fail("invalid calendar date")


def _fail(reason: str):
    raise LifecycleError(reason)


def _would_cycle(graph: dict, relation_type: str, from_id: str, to_id: str) -> bool:
    if from_id == to_id:
        return True
    seen, stack = set(), [to_id]
    while stack:
        node = stack.pop()
        if node == from_id:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(r["to_id"] for r in graph["relations"].values()
                     if r["relation_type"] == relation_type and r["from_id"] == node and r["active"])
    return False


def _supersession_cycle(graph: dict, entity_id: str, replacement_id: str) -> bool:
    node, seen = replacement_id, set()
    while node is not None and node not in seen:
        if node == entity_id:
            return True
        seen.add(node)
        node = graph["entities"][node].get("replacement_id")
    return False


def _event_record(event: dict, prior: dict | None = None) -> dict:
    """Build an immutable validated history entry for graph['events']."""
    kind = event["event_type"]
    record: dict = {"event_id": event["event_id"], "event_type": kind}
    if kind == "entity_registered":
        record.update(
            entity_id=event["entity_id"],
            entity_kind=event["entity_kind"],
            revision=event["revision"],
        )
    elif kind == "relation_added":
        record.update(
            relation_id=event["relation_id"],
            relation_type=event["relation_type"],
            from_id=event["from_id"],
            to_id=event["to_id"],
            from_revision=event["from_revision"],
            to_revision=event["to_revision"],
            effective_from=event["effective_from"],
        )
    elif kind == "relation_ended":
        record.update(relation_id=event["relation_id"], effective_to=event["effective_to"])
    else:
        record.update(
            entity_id=event["entity_id"],
            from_state=prior["state"] if prior is not None else None,
            to_state=event["new_state"],
            reason_code=event["reason_code"],
            replacement_known=event["replacement_known"],
            replacement_id=event.get("replacement_id"),
            effective_date=event["effective_date"],
            prior=prior,
        )
    return record


def _apply(graph: dict, event: dict) -> dict | None:
    ents, rels = graph["entities"], graph["relations"]
    kind = event["event_type"]
    if kind == "entity_registered":
        if event["entity_id"] in ents or len(ents) >= MAX_ENTITIES:
            _fail("entity already registered or graph full")
        ents[event["entity_id"]] = {"kind": event["entity_kind"], "revision": event["revision"],
                                    "state": "active", "reason_code": None, "replacement_id": None,
                                    "replacement_known": False, "effective_date": None}
        return None
    if kind == "relation_added":
        rule = RELATION_RULES.get(event["relation_type"])
        src, dst = ents.get(event["from_id"]), ents.get(event["to_id"])
        if src is None or dst is None:
            _fail("dangling relation endpoint")
        if event["relation_id"] in rels:
            _fail("duplicate relation")
        if src["kind"] not in rule[0] or dst["kind"] not in rule[1]:
            _fail("wrong-kind relation")
        if event["relation_type"] == "supersedes" and src["kind"] != dst["kind"]:
            _fail("wrong-kind relation")
        if not EFFECTS[src["state"]]["accepts_new_relations"] or not EFFECTS[dst["state"]]["accepts_new_relations"]:
            _fail("endpoint does not accept new relations")
        if event["from_revision"] != src["revision"] or event["to_revision"] != dst["revision"]:
            _fail("relation revision mismatch")
        if any(r["active"] and r["relation_type"] == event["relation_type"]
               and r["from_id"] == event["from_id"] and r["to_id"] == event["to_id"]
               for r in rels.values()):
            _fail("duplicate active relation")
        if rule[3] and _would_cycle(graph, event["relation_type"], event["from_id"], event["to_id"]):
            _fail("forbidden cycle")
        if rule[2] is not None and sum(1 for r in rels.values() if r["active"]
                                       and r["relation_type"] == event["relation_type"]
                                       and r["from_id"] == event["from_id"]) >= rule[2]:
            _fail("multiplicity exceeded")
        _valid_date(event["effective_from"])
        rels[event["relation_id"]] = {
            "relation_type": event["relation_type"],
            "from_id": event["from_id"],
            "to_id": event["to_id"],
            "from_revision": event["from_revision"],
            "to_revision": event["to_revision"],
            "evidence_ids": list(event["evidence_ids"]),
            "effective_from": event["effective_from"],
            "active": True,
            "effective_to": None,
        }
        return None
    if kind == "relation_ended":
        _valid_date(event["effective_to"])
        rel = rels.get(event["relation_id"])
        if rel is None or not rel["active"]:
            _fail("unknown or already ended relation")
        if event["effective_to"] < rel["effective_from"]:
            _fail("relation ends before it starts")
        rel["active"], rel["effective_to"] = False, event["effective_to"]
        return None
    _valid_date(event["effective_date"])
    ent = ents.get(event["entity_id"])
    if ent is None:
        _fail("unknown entity")
    if ent["effective_date"] is not None and event["effective_date"] < ent["effective_date"]:
        _fail("lifecycle event out of order")
    new = event["new_state"]
    if new not in ALLOWED_TRANSITIONS[ent["state"]]:
        _fail("transition not allowed")
    if event["reason_code"] not in ALLOWED_REASONS[new]:
        _fail("reason_code not allowed for state")
    rep = event.get("replacement_id")
    if event["replacement_known"] != (rep is not None):
        _fail("replacement flag and id disagree")
    if rep is not None:
        if new not in STATES_ALLOWING_REPLACEMENT:
            _fail("replacement not allowed for state")
        target = ents.get(rep)
        if target is None:
            _fail("dangling replacement")
        if target["kind"] != ent["kind"] or rep == event["entity_id"]:
            _fail("wrong-kind replacement")
        if target["state"] not in AVAILABLE_REPLACEMENT_STATES:
            _fail("replacement is not available")
        if _supersession_cycle(graph, event["entity_id"], rep):
            _fail("forbidden cycle")
    prior = {
        "state": ent["state"],
        "reason_code": ent["reason_code"],
        "replacement_id": ent["replacement_id"],
        "replacement_known": ent["replacement_known"],
        "effective_date": ent["effective_date"],
    }
    ent.update(state=new, reason_code=event["reason_code"], replacement_id=rep,
               replacement_known=event["replacement_known"], effective_date=event["effective_date"])
    return prior


def apply_events(graph: dict, events: list) -> dict:
    """Apply a batch atomically. Returns the new graph; the input is not changed.

    Any invalid event rejects the whole batch (dangling, cyclic, wrong-kind,
    unknown transition, duplicate event id). Nothing is half applied.
    """
    if not isinstance(events, list) or not events or len(events) > MAX_BATCH:
        _fail("invalid event batch")
    validator = _validator()
    work = copy.deepcopy(graph)
    seen = {e["event_id"] for e in work["events"]}
    for event in events:
        if not validator.is_valid(event):
            _fail("invalid synthetic entity event")
        if event["event_id"] in seen:
            _fail("duplicate event id")
        seen.add(event["event_id"])
        prior = _apply(work, event)
        work["events"].append(_event_record(event, prior))
    return work


def tombstone(graph: dict, entity_id: str) -> dict:
    """Public tombstone: why it is unavailable and whether a replacement is known.

    No other entity fields are returned, so withdrawn content cannot leak. A
    replacement is named only if it is itself still available.
    """
    ent = graph["entities"].get(entity_id)
    if ent is None:
        _fail("unknown entity")
    if not EFFECTS[ent["state"]]["tombstone"]:
        _fail("entity has no tombstone")
    rep = ent["replacement_id"]
    named = rep if rep is not None and graph["entities"][rep]["state"] in AVAILABLE_REPLACEMENT_STATES else None
    return {"entity_id": entity_id, "state": ent["state"], "reason_code": ent["reason_code"],
            "effective_date": ent["effective_date"], "replacement_known": ent["replacement_known"],
            "replacement_id": named, "synthetic": True}


def impact(graph: dict, entity_id: str) -> list:
    """Entities that depend on this one, directly or through other relations.

    Offerings, benchmarks, builds and exports are traced through active
    relations. Result is sorted and carries the first-found relation path.
    """
    if entity_id not in graph["entities"]:
        _fail("unknown entity")
    found, frontier = {}, [entity_id]
    while frontier:
        node = frontier.pop()
        for rel in graph["relations"].values():
            if rel["active"] and rel["to_id"] == node and rel["from_id"] not in found and rel["from_id"] != entity_id:
                found[rel["from_id"]] = {"entity_id": rel["from_id"], "kind": graph["entities"][rel["from_id"]]["kind"],
                                         "via_relation": rel["relation_type"], "via": node}
                frontier.append(rel["from_id"])
    return [found[k] for k in sorted(found)]


def effects_for(graph: dict, entity_id: str) -> dict:
    ent = graph["entities"].get(entity_id)
    if ent is None:
        _fail("unknown entity")
    return {"state": ent["state"], **EFFECTS[ent["state"]]}
