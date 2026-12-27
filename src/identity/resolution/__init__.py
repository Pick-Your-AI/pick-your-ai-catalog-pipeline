"""Synthetic, reversible entity resolution (CP-05.02 draft).

Offline and pure. Matching only proposes. A merge, split or undo is an
append-only decision. No stable ID or record is ever deleted or rewritten; an
old ID resolves to a survivor through a redirect, and any earlier chain
position can be replayed. A synthetic decision is never an independent review.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import re
from typing import Any, Iterable, Mapping

from jsonschema import Draft202012Validator

_URN = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,127}\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_SCHEMA = json.loads((Path(__file__).resolve().parents[3] / "schemas/resolution-decision.schema.json").read_bytes())
_VALIDATOR = Draft202012Validator(_SCHEMA)
MAX_RECORDS = 4096


class ResolutionError(ValueError):
    """Fixed-text error; submitted values are never echoed."""


def _non_empty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _record(r: Any) -> dict[str, Any]:
    if (not isinstance(r, dict) or not isinstance(r.get("id"), str) or _URN.fullmatch(r["id"]) is None
            or not isinstance(r.get("kind"), str)):
        raise ResolutionError("malformed record")
    external_ids = r.get("external_ids", [])
    if not isinstance(external_ids, list) or not all(
            isinstance(e, dict) and _non_empty_text(e.get("scheme")) and _non_empty_text(e.get("value"))
            for e in external_ids):
        raise ResolutionError("malformed record")
    return r


def propose(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Confidence-scoped merge proposals. Never merges anything.

    Order: exact artifact hash, then scoped external ID, then label text.
    Different kinds never match, so a family, a release and a provider
    offering cannot collapse. A fork never matches its original. A blank
    label is not evidence, and neither is a `sha256` that is not 64 lowercase
    hex characters. Even an `exact` proposal still needs a recorded decision.
    Pairs are ordered by ID, so input order does not matter.
    """
    items = [_record(r) for r in records]
    if len(items) > MAX_RECORDS:
        raise ResolutionError("too many records")
    items.sort(key=lambda r: r["id"])
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if a["id"] == b["id"]:
                raise ResolutionError("duplicate id")
            if a["kind"] != b["kind"]:
                continue
            reasons: list[str] = []
            evidence: list[str] = []
            digest = a.get("sha256")
            if digest == b.get("sha256") and isinstance(digest, str) and _SHA256.fullmatch(digest):
                reasons.append("same_artifact_hash"); evidence.append("sha256")
            shared = {(e["scheme"], e["value"]) for e in a.get("external_ids", [])} & \
                     {(e["scheme"], e["value"]) for e in b.get("external_ids", [])}
            if shared:
                reasons.append("same_scoped_external_id"); evidence.append("external_id")
            fuzzy = (not reasons and _non_empty_text(a.get("label")) and a.get("label") == b.get("label"))
            if fuzzy:
                reasons.append("same_label_only"); evidence.append("label")
            if not reasons:
                continue
            collisions = []
            if a.get("forked_from") == b["id"] or b.get("forked_from") == a["id"]:
                collisions.append("fork_vs_original")
            if a.get("route") != b.get("route") or a.get("region") != b.get("region"):
                collisions.append("provider_route_differs")
            if a.get("version") != b.get("version"):
                collisions.append("release_version_differs")
            if (a.get("sha256") or None) != (b.get("sha256") or None):
                collisions.append("artifact_hash_differs")
            if "fork_vs_original" in collisions:
                continue  # never proposed
            exact = not fuzzy and not collisions
            out[(a["id"], b["id"])] = {
                "synthetic": True, "left": a["id"], "right": b["id"],
                "confidence": "exact" if exact else "low", "reasons": reasons,
                "evidence": evidence, "collisions": collisions,
                "needs_review": True}  # every merge needs a recorded decision
    return [out[k] for k in sorted(out)]


def check_decision(decision: Any) -> dict[str, Any]:
    if not isinstance(decision, dict) or next(_VALIDATOR.iter_errors(decision), None) is not None:
        raise ResolutionError("invalid decision")
    return decision


class Resolution:
    """Append-only decision chain with replayable views."""

    def __init__(self, entity_ids: Iterable[str]) -> None:
        self._ids = frozenset(entity_ids)
        if not self._ids or not all(isinstance(i, str) and _URN.fullmatch(i) for i in self._ids):
            raise ResolutionError("entity ids must be synthetic URNs")
        self._chain: list[dict[str, Any]] = []

    def __len__(self) -> int:
        return len(self._chain)

    def _redirects(self, upto: int | None, chain: list[dict[str, Any]] | None = None) -> dict[str, str]:
        chain = self._chain if chain is None else chain
        red: dict[str, str] = {}
        owner: dict[str, str] = {}
        split_owner: dict[str, str] = {}
        split_state: dict[str, str] = {}
        done: dict[str, dict[str, Any]] = {}
        for d in chain[: len(chain) if upto is None else upto]:
            done[d["decision_id"]] = d
            self._apply(red, d, done, owner, split_owner, split_state)
        return red

    @staticmethod
    def _apply(
        red: dict[str, str],
        d: dict[str, Any],
        done: Mapping[str, Mapping[str, Any]],
        owner: dict[str, str] | None = None,
        split_owner: dict[str, str] | None = None,
        split_state: dict[str, str] | None = None,
    ) -> None:
        if owner is None:
            owner = {}
        if split_owner is None:
            split_owner = {}
        if split_state is None:
            split_state = {}

        def root(x: str) -> str:
            while x in red:
                x = red[x]
            return x

        def unlink(alias: str, surv: str, target_id: str | None = None) -> str:
            # Never strand another alias on an ID that stops being merged, and never
            # let an undo of an older merge remove a redirect created by a newer merge.
            if red.get(alias) != surv:
                raise ResolutionError("split target is not merged into that survivor")
            if target_id is not None and owner.get(alias) != target_id:
                raise ResolutionError("split target is not merged by that decision")
            if alias in red.values():
                raise ResolutionError("another alias still resolves through that alias")
            del red[alias]
            split_state.pop(alias, None)
            return owner.pop(alias, "")

        def link(alias: str, surv: str, decision_id: str) -> None:
            if alias in red or root(surv) == alias:
                raise ResolutionError("merge would orphan or loop")
            red[alias] = surv
            owner[alias] = decision_id
            split_state.pop(alias, None)

        act = d["action"]
        if act == "undo":
            t = done[d["undoes"]]
            # undo of a merge removes its redirect; undo of a split restores it only if not superseded
            if t["action"] == "merge":
                unlink(t["alias_id"], t["survivor_id"], target_id=t["decision_id"])
            else:
                if split_state.get(t["alias_id"]) != t["decision_id"]:
                    raise ResolutionError("split target was superseded by a later decision")
                link(t["alias_id"], t["survivor_id"], split_owner.get(t["decision_id"], ""))
            return
        if act == "merge":
            link(d["alias_id"], d["survivor_id"], d["decision_id"])
        else:  # split
            split_owner[d["decision_id"]] = unlink(d["alias_id"], d["survivor_id"])
            split_state[d["alias_id"]] = d["decision_id"]

    def record(self, decision: Any) -> dict[str, Any]:
        """Validate fully, then append. A failed decision changes nothing."""
        d = check_decision(decision)
        if any(x["decision_id"] == d["decision_id"] for x in self._chain):
            raise ResolutionError("duplicate decision id")
        if d["action"] == "undo":
            target = next((x for x in self._chain if x["decision_id"] == d.get("undoes")), None)
            if target is None or target["action"] == "undo":
                raise ResolutionError("undo needs an earlier merge or split")
            if any(x["action"] == "undo" and x.get("undoes") == target["decision_id"] for x in self._chain):
                raise ResolutionError("decision already undone")
        else:
            if d.get("alias_id") is None or d.get("survivor_id") is None:
                raise ResolutionError("alias_id and survivor_id are required")
            if d["alias_id"] == d["survivor_id"] or not {d["alias_id"], d["survivor_id"]} <= self._ids:
                raise ResolutionError("unknown or identical entity")
        # dry run on a copy of the chain
        stored = copy.deepcopy(d)
        self._redirects(None, self._chain + [stored])
        self._chain.append(stored)
        return copy.deepcopy(stored)

    def _validate_query(self, entity_id: Any, upto: int | None) -> None:
        if not isinstance(entity_id, str) or entity_id not in self._ids:
            raise ResolutionError("unknown entity")
        if upto is not None and not (type(upto) is int and 0 <= upto <= len(self._chain)):
            raise ResolutionError("replay position out of range")

    def resolve(self, entity_id: str, upto: int | None = None) -> str:
        """Survivor of an ID. `upto` replays an earlier chain position (a pin)."""
        self._validate_query(entity_id, upto)
        red = self._redirects(upto)
        while entity_id in red:
            entity_id = red[entity_id]
        return entity_id

    def claims_for(self, entity_id: str, claims: Mapping[str, str], upto: int | None = None) -> list[str]:
        """Claim IDs whose owner resolves to the entity. Claims are never edited."""
        self._validate_query(entity_id, upto)
        if not isinstance(claims, Mapping):
            raise ResolutionError("malformed claims")
        red = self._redirects(upto)
        out: list[str] = []
        for c, owner in claims.items():
            if not isinstance(owner, str) or owner not in self._ids:
                raise ResolutionError("unknown entity")
            cur = owner
            while cur in red:
                cur = red[cur]
            if cur == entity_id:
                out.append(c)
        return sorted(out)
