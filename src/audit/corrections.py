"""Synthetic correction and decision events on the offline audit chain (CP-06.04).

Draft only. An actor reference here is an unauthenticated label. Nothing in this
module proves that a review happened, grants rights or releases anything. A
correction appends a new event and never changes or removes an earlier one.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from src.audit import chain

_STAGE_BEFORE = {"accepted": "attempted", "released": "accepted"}


class CorrectionError(ValueError):
    """Invalid, unsafe or inconsistent correction event."""


def _schema_validator() -> Draft202012Validator:
    path = Path(__file__).resolve().parents[2] / "schemas/audit-event.schema.json"
    return Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))


def _instant(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise CorrectionError("Invalid calendar instant") from None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode_event(event: dict) -> bytes:
    """Deterministic ASCII JSON bytes for a schema-valid event."""
    if type(event) is not dict:
        raise CorrectionError("Event must be an object")
    # Error text never echoes submitted values.
    if next(_schema_validator().iter_errors(event), None) is not None:
        raise CorrectionError("Event does not match the draft audit-event schema")
    return json.dumps(event, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def _decoded(entries: tuple[chain.Entry, ...]) -> list[tuple[chain.Entry, dict]]:
    # Chain verification already rejected duplicate keys and bad JSON.
    return [(entry, json.loads(entry.event)) for entry in entries]


def _superseded(decoded) -> dict[str, tuple[int, dict]]:
    """Map target event ID to (sequence, superseding event)."""
    result = {}
    for entry, event in decoded:
        target = event.get("supersedes")
        if target is not None:
            result[target["event_id"]] = (entry.sequence, event)
    return result


def _check_new(event: dict, event_bytes: bytes, affected: bytes, decoded) -> None:
    subject = event["subject"]
    if _sha(affected) != subject["object_sha256"]:
        raise CorrectionError("Subject hash does not match the supplied object bytes")
    if any(old["event_id"] == event["event_id"] for _, old in decoded):
        raise CorrectionError("Event identity is already recorded")
    start = _instant(event["effective_from"])
    if "effective_until" in event and _instant(event["effective_until"]) <= start:
        raise CorrectionError("Effective interval must end after it starts")
    replaced = _superseded(decoded)

    target_ref = event.get("supersedes")
    if target_ref is not None:
        matches = [(entry, old) for entry, old in decoded
                   if old["event_id"] == target_ref["event_id"]]
        if not matches:
            raise CorrectionError("Superseded event is not in the chain")
        entry, old = matches[0]
        if _sha(entry.event) != target_ref["event_sha256"]:
            raise CorrectionError("Superseded event hash does not match the retained bytes")
        if old["subject"]["object_id"] != subject["object_id"]:
            raise CorrectionError("A correction must name the same subject object")
        object_events = [item for _, item in decoded
                         if item["subject"]["object_id"] == subject["object_id"]]
        if old["event_id"] in replaced:
            raise CorrectionError("Event is already superseded; supersede the latest event")
        if old["event_id"] != object_events[-1]["event_id"]:
            raise CorrectionError("A correction must supersede the latest event for the object")
        if _instant(old["effective_from"]) > start:
            raise CorrectionError("Correction cannot start before the event it supersedes")
        if event["kind"] == "correction" and old["subject"]["object_sha256"] == subject["object_sha256"] \
                and old["outcome"] == event["outcome"]:
            raise CorrectionError("A correction must change the object or the recorded outcome")
    elif event["kind"] == "correction":
        advance_from = "planned" if event["stage"] == "attempted" else _STAGE_BEFORE.get(event["stage"])
        stages = [old for _, old in decoded
                  if old["kind"] == "correction" and old["stage"] == advance_from
                  and old["outcome"] == "succeeded" and old["event_id"] not in replaced
                  and old["subject"] == subject]
        if advance_from is None or not stages:
            raise CorrectionError("A correction must supersede an event or advance a prior correction stage")
        if all(_instant(old["effective_from"]) > start for old in stages):
            raise CorrectionError("Stage cannot start before the stage it advances from")

    needed = _STAGE_BEFORE.get(event["stage"])
    if needed is not None and event["outcome"] == "succeeded":
        prior = [old for _, old in decoded
                 if old["kind"] == event["kind"] and old["stage"] == needed
                 and old["outcome"] == "succeeded" and old["event_id"] not in replaced
                 and old["subject"] == subject]
        if not prior:
            raise CorrectionError("Stage needs a prior unsuperseded successful stage for the same object")
        if all(_instant(old["effective_from"]) > start for old in prior):
            raise CorrectionError("Stage cannot start before the stage it advances from")
        if event["stage"] == "accepted":
            if event["actor"]["role"] != "reviewer":
                raise CorrectionError("Acceptance must name a reviewer role")
            if any(old["actor"]["ref"] == event["actor"]["ref"] for old in prior):
                raise CorrectionError("Acceptance cannot reuse the actor of the attempt")


def record(entries: tuple[chain.Entry, ...], *, chain_id: str, expected_head: str,
           expected_count: int, event: dict, object_bytes: bytes) -> tuple[chain.Entry, ...]:
    """Verify the chain, check the event against its history and append it."""
    chain.verify(entries, chain_id=chain_id, expected_head=expected_head,
                 expected_count=expected_count)
    event_bytes = encode_event(event)
    _check_new(event, event_bytes, object_bytes, _decoded(entries))
    return chain.append(entries, chain_id=chain_id, event=event_bytes,
                        affected_objects={event["subject"]["object_id"]: object_bytes},
                        expected_head=expected_head, expected_count=expected_count)


def history(entries: tuple[chain.Entry, ...], *, chain_id: str, expected_head: str,
            expected_count: int, object_id: str) -> tuple[dict, ...]:
    """Ordered history of one object with superseded facts kept and marked.

    A superseded event stays in the result. Its effective interval ends at the
    start of the event that supersedes it, unless it already ended earlier.
    """
    chain.verify(entries, chain_id=chain_id, expected_head=expected_head,
                 expected_count=expected_count)
    decoded = _decoded(entries)
    replaced = _superseded(decoded)
    rows = []
    for entry, event in decoded:
        if event["subject"]["object_id"] != object_id:
            continue
        end = event.get("effective_until")
        by = replaced.get(event["event_id"])
        if by is not None:
            successor_start = by[1]["effective_from"]
            if end is None or _instant(successor_start) < _instant(end):
                end = successor_start
        rows.append({
            "sequence": entry.sequence, "event_id": event["event_id"],
            "kind": event["kind"], "stage": event["stage"],
            "outcome": event["outcome"], "object_sha256": event["subject"]["object_sha256"],
            "effective_from": event["effective_from"], "effective_until": end,
            "superseded_by": by[1]["event_id"] if by else None,
            "supersession_reason": by[1]["reason"] if by else None,
        })
    return tuple(rows)
