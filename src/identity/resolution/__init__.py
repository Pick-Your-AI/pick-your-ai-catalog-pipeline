"""Synthetic, reversible entity resolution (CP-05.02 draft).

Offline and pure. Matching only proposes. A merge, split or undo is an
append-only decision. No stable ID or record is ever deleted or rewritten; an
old ID resolves to a survivor through a redirect, and any earlier chain
position can be replayed. A synthetic decision is never an independent review.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Iterable, Mapping

from jsonschema import Draft202012Validator

_URN = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,127}\Z")
_SCHEMA = json.loads((Path(__file__).resolve().parents[3] / "schemas/resolution-decision.schema.json").read_bytes())
_VALIDATOR = Draft202012Validator(_SCHEMA)
MAX_RECORDS = 4096


class ResolutionError(ValueError):
    """Fixed-text error; submitted values are never echoed."""


def _record(r: Any) -> dict[str, Any]:
    if (not isinstance(r, dict) or not isinstance(r.get("id"), str) or _URN.fullmatch(r["id"]) is None
            or not isinstance(r.get("kind"), str)):
        raise ResolutionError("malformed record")
    return r


def propose(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Confidence-scoped merge proposals. Never merges anything.

    Order: exact artifact hash, then scoped external ID, then label text.
    Different kinds never match, so a family, a release and a provider
    offering cannot collapse. A fork never matches its original. Even an
    `exact` proposal still needs a recorded decision.
    """
    items = [_record(r) for r in records]
    if len(items) > MAX_RECORDS:
        raise ResolutionError("too many records")
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if a["id"] == b["id"]:
                raise ResolutionError("duplicate id")
            if a["kind"] != b["kind"]:
                continue
            reasons: list[str] = []
            evidence: list[str] = []
            if a.get("sha256") and a.get("sha256") == b.get("sha256"):
                reasons.append("same_artifact_hash"); evidence.append("sha256")
            shared = {(e["scheme"], e["value"]) for e in a.get("external_ids", [])} & \
                     {(e["scheme"], e["value"]) for e in b.get("external_ids", [])}
            if shared:
                reasons.append("same_scoped_external_id"); evidence.append("external_id")
            fuzzy = (not reasons and isinstance(a.get("label"), str) and a.get("label") == b.get("label"))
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
        done: dict[str, dict[str, Any]] = {}
        for d in chain[: len(chain) if upto is None else upto]:
            done[d["decision_id"]] = d
            self._apply(red, d, done)
        return red

    @staticmethod
    def _apply(red: dict[str, str], d: dict[str, Any], done: Mapping[str, Mapping[str, Any]]) -> None:
        def root(x: str) -> str:
            while x in red:
                x = red[x]
            return x
        def unlink(alias: str, surv: str) -> None:
            # Never strand another alias on an ID that stops being merged.
            if red.get(alias) != surv:
                raise ResolutionError("split target is not merged into that survivor")
            if alias in red.values():
                raise ResolutionError("another alias still resolves through that alias")
            del red[alias]

        def link(alias: str, surv: str) -> None:
            if alias in red or root(surv) == alias:
                raise ResolutionError("merge would orphan or loop")
            red[alias] = surv

        act = d["action"]
        if act == "undo":
            t = done[d["undoes"]]
            # undo of a merge removes its redirect; undo of a split restores it
            if t["action"] == "merge":
                unlink(t["alias_id"], t["survivor_id"])
            else:
                link(t["alias_id"], t["survivor_id"])
            return
        if act == "merge":
            link(d["alias_id"], d["survivor_id"])
        else:  # split
            unlink(d["alias_id"], d["survivor_id"])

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
        self._redirects(None, self._chain + [d])
        self._chain.append(dict(d))
        return d

    def resolve(self, entity_id: str, upto: int | None = None) -> str:
        """Survivor of an ID. `upto` replays an earlier chain position (a pin)."""
        if entity_id not in self._ids:
            raise ResolutionError("unknown entity")
        if upto is not None and not (type(upto) is int and 0 <= upto <= len(self._chain)):
            raise ResolutionError("replay position out of range")
        red = self._redirects(upto)
        while entity_id in red:
            entity_id = red[entity_id]
        return entity_id

    def claims_for(self, entity_id: str, claims: Mapping[str, str], upto: int | None = None) -> list[str]:
        """Claim IDs whose owner resolves to the entity. Claims are never edited."""
        return sorted(c for c, owner in claims.items() if self.resolve(owner, upto) == entity_id)
