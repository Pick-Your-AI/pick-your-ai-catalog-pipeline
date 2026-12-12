"""Synthetic rights-change impact and stop-publication controls (CP-03.04).

Pure offline code. It reads synthetic events and a synthetic dependency
inventory. It sends nothing, deletes nothing and publishes nothing. Every
output is a proposal for an operator; a consumer owner must act through an
approved mechanism. Reinstating a withdrawn decision is not supported here
and needs a new reviewed decision.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Iterable, Mapping

from jsonschema import Draft202012Validator

KINDS = ("observation", "projection", "snapshot", "channel")
# Every change kind stops use at once. A dispute fails closed until resolved.
_STOPPING = frozenset({"expiry", "withdrawal", "dispute", "corrected_interpretation"})
_URN = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]*\Z")


class RightsChangeError(ValueError):
    """A malformed or unsafe synthetic input was rejected."""


def _schema() -> Draft202012Validator:
    path = Path(__file__).resolve().parents[2] / "schemas/rights-change-event.schema.json"
    return Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))


def check_event(event: Any) -> dict[str, Any]:
    if not isinstance(event, dict) or next(_schema().iter_errors(event), None) is not None:
        # Messages can echo submitted values, so none are returned.
        raise RightsChangeError("invalid rights change event")
    if event["effective_at"] > event["recorded_at"] and event["change_kind"] != "expiry":
        raise RightsChangeError("effective_at cannot be later than recorded_at except for expiry")
    return dict(event)


class RightsLedger:
    """Append-only history of rights events. Past events are never edited."""

    def __init__(self) -> None:
        self._events: list[dict[str, Any]] = []

    def record(self, event: Any) -> dict[str, Any]:
        event = check_event(event)
        if any(e["event_id"] == event["event_id"] for e in self._events):
            raise RightsChangeError("duplicate event_id")
        self._events.append(event)
        return event

    def history(self, decision_id: str) -> tuple[dict[str, Any], ...]:
        """Events for one decision, by effective time then record order."""
        picked = [e for e in self._events if e["decision_id"] == decision_id]
        return tuple(sorted(picked, key=lambda e: e["effective_at"]))

    def stopped(self, decision_id: str, at: str) -> bool:
        """True when any stopping event for the decision is effective at `at`."""
        return any(e["change_kind"] in _STOPPING and e["effective_at"] <= at
                   for e in self._events if e["decision_id"] == decision_id)

    def stopped_decisions(self, at: str) -> frozenset[str]:
        return frozenset(e["decision_id"] for e in self._events
                         if e["change_kind"] in _STOPPING and e["effective_at"] <= at)


def _items(inventory: Mapping[str, Any]) -> Iterable[tuple[str, dict[str, Any]]]:
    if not isinstance(inventory, Mapping):
        raise RightsChangeError("inventory must be an object")
    for kind in KINDS:
        for item in inventory.get(kind, []):
            if (not isinstance(item, dict) or not isinstance(item.get("id"), str)
                    or _URN.fullmatch(item["id"]) is None
                    or not isinstance(item.get("decision_ids"), list)
                    or not all(isinstance(d, str) for d in item["decision_ids"])):
                raise RightsChangeError("malformed inventory item")
            yield kind, item


def affected(decision_id: str, inventory: Mapping[str, Any]) -> dict[str, list[str]]:
    """Minimal sorted list of inventory ids that depend on the decision, by kind."""
    out: dict[str, list[str]] = {kind: [] for kind in KINDS}
    for kind, item in _items(inventory):
        if decision_id in item["decision_ids"]:
            out[kind].append(item["id"])
    return {kind: sorted(set(ids)) for kind, ids in out.items()}


def may_publish(item: Mapping[str, Any], ledger: RightsLedger, at: str) -> bool:
    """False when any decision the item depends on is stopped. Fails closed.

    Use the same check for a first run, a replay, a retry and a rollback.
    An item with no recorded decision dependency is never publishable.
    """
    ids = item.get("decision_ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(d, str) for d in ids):
        return False
    stopped = ledger.stopped_decisions(at)
    return not any(d in stopped for d in ids)


def rollback_targets(snapshots: Iterable[Mapping[str, Any]], ledger: RightsLedger, at: str) -> list[str]:
    """Prior snapshots that a rollback may still select, newest first."""
    ok = [s for s in snapshots if may_publish(s, ledger, at)]
    return [s["id"] for s in sorted(ok, key=lambda s: s["released_at"], reverse=True)]


def plan_withdrawal(event: Any, inventory: Mapping[str, Any]) -> dict[str, Any]:
    """Proposal only: quarantine new runs, then invalidate listed pointers.

    Channel notices are addressed to the owning consumer workflow, which must
    act through its own approved mechanism. Nothing is sent from here.
    """
    event = check_event(event)
    hit = affected(event["decision_id"], inventory)
    return {
        "synthetic": True,
        "event_id": event["event_id"],
        "decision_id": event["decision_id"],
        "quarantine_new_runs": True,
        "affected": hit,
        "invalidate_pointers": hit["snapshot"],
        "notify_consumer_workflows": hit["channel"],
    }
