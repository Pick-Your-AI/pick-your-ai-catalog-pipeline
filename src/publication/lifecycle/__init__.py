"""Synthetic release lifecycle, rollback and withdrawal for CP-10.03 (draft).

An in-memory rehearsal. It stores nothing durable, sends no message, deletes
no real object and changes no real channel. Rights, integrity and approver
checks are explicit inputs. This draft selects no retention period, key
custody (D-011) or pointer contract (D-012).

Rules kept here:
- States are distinct: current, superseded, faulty, withdrawn, legally_restricted.
  A faulty, withdrawn or legally restricted release never becomes current again.
- Rollback re-checks rights now. The newest older release is not chosen just
  because it was once valid.
- With no eligible release, a channel is left with no current release. It does
  not keep a bad one.
- A withdrawn field stays withdrawn. Every serving path (current, cache,
  archive, replay, consumer fallback) goes through one check.
- The audit list is append-only and keeps failed releases.
- Acknowledgement duties are recorded as pending. This module never records
  that a consumer acknowledged.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
import re
from typing import Any, Callable, Mapping

_ID = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,250}\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
STATES = ("current", "superseded", "faulty", "withdrawn", "legally_restricted")
_STICKY = ("faulty", "withdrawn", "legally_restricted")
SERVING_PATHS = ("current", "cache", "archive", "replay", "consumer_fallback")
# Disposition names only. No duration is chosen: periods are [gap] until accepted.
RETENTION = {
    "current": {"payload": "serve", "payload_discoverable": True,
                "audit_metadata": "retain", "audit_discoverable": True},
    "superseded": {"payload": "retain", "payload_discoverable": True,
                   "audit_metadata": "retain", "audit_discoverable": True},
    "faulty": {"payload": "retain_restricted", "payload_discoverable": False,
               "audit_metadata": "retain", "audit_discoverable": True},
    "withdrawn": {"payload": "retain_restricted", "payload_discoverable": False,
                  "audit_metadata": "retain", "audit_discoverable": True},
    "legally_restricted": {"payload": "remove_pending_decision", "payload_discoverable": False,
                           "audit_metadata": "retain_minimal", "audit_discoverable": False},
}
_ACK = {"faulty": "notify", "withdrawn": "required", "legally_restricted": "required"}


class LifecycleError(ValueError):
    """Malformed input or a forbidden change. Fixed text only."""


@dataclass(frozen=True)
class Gates:
    """Checks owned by others. All required, no defaults.

    rights_eligible(release_id, field_ids, channel) -> bool  (evaluated now)
    integrity_ok(release_id, payload_sha256) -> bool
    Each must return exactly True. Anything else, or an exception, refuses.
    """
    rights_eligible: Callable[[str, tuple, str], bool]
    integrity_ok: Callable[[str, str], bool]


def _gate(call: Callable, *args: Any) -> bool:
    try:
        return call(*args) is True
    except Exception:
        return False


def _identifier(value: Any) -> str:
    if type(value) is not str or not _ID.fullmatch(value):
        raise LifecycleError("expected a synthetic urn:pya:synthetic: identifier")
    return value


def retention_for(state: str) -> dict:
    """Payload and public audit metadata have separate rules."""
    if state not in RETENTION:
        raise LifecycleError("unknown lifecycle state")
    return dict(RETENTION[state])


class WithdrawalLedger:
    """Append-only set of withdrawn field identifiers. There is no remove."""

    def __init__(self) -> None:
        self._fields: dict[str, str] = {}

    def add(self, field_ids: frozenset, reason: str) -> None:
        for field in field_ids:
            if reason == "legally_restricted" or field not in self._fields:
                self._fields[field] = reason

    def withdrawn(self, field_id: str) -> bool:
        return field_id in self._fields

    def reason(self, field_id: str) -> str | None:
        return self._fields.get(field_id)


class ReleaseHistory:
    """Releases per channel, one optional current pointer per channel, one audit list."""

    def __init__(self, ledger: WithdrawalLedger | None = None) -> None:
        if ledger is not None and type(ledger) is not WithdrawalLedger:
            raise LifecycleError("explicit withdrawal ledger is required")
        # One ledger per history: bound here or on first use, never replaced.
        self._ledger: WithdrawalLedger | None = ledger
        self._releases: dict[str, dict] = {}
        self._current: dict[str, str] = {}
        self._max_sequence: dict[str, int] = {}
        self._audit: list[dict] = []

    def _bound(self, ledger: Any) -> WithdrawalLedger:
        if type(ledger) is not WithdrawalLedger:
            raise LifecycleError("explicit withdrawal ledger is required")
        if self._ledger is None:
            self._ledger = ledger
        elif ledger is not self._ledger:
            raise LifecycleError("withdrawal ledger is not the one bound to this history")
        return ledger

    def servable_fields(self, path: str, release_id: str) -> frozenset:
        """Serving read through this history's bound ledger."""
        if self._ledger is None:
            self._ledger = WithdrawalLedger()
        return servable_fields(path, self.release(release_id), self._ledger)

    # -- reading
    def release(self, release_id: str) -> dict:
        try:
            return dict(self._releases[release_id])
        except KeyError:
            raise LifecycleError("unknown release") from None

    def current(self, channel: str) -> str | None:
        return self._current.get(channel)

    def audit(self) -> list[dict]:
        return copy.deepcopy(self._audit)

    def _log(self, action: str, **details: Any) -> dict:
        entry = dict(details, action=action, audit_seq=len(self._audit) + 1, synthetic=True)
        self._audit.append(entry)
        return copy.deepcopy(entry)

    # -- changes
    def promote(self, release_id: str, channel: str, sequence: int, payload_sha256: str,
                field_ids: list, ledger: WithdrawalLedger) -> None:
        """Record a new current release. The prior current becomes superseded."""
        ledger = self._bound(ledger)
        _identifier(release_id); _identifier(channel)
        if release_id in self._releases:
            raise LifecycleError("release identity already used")
        if type(sequence) is not int or not 1 <= sequence <= 2**31 - 1:
            raise LifecycleError("expected a positive integer sequence")
        if type(payload_sha256) is not str or not _DIGEST.fullmatch(payload_sha256):
            raise LifecycleError("expected a lowercase SHA-256 digest")
        if type(field_ids) is not list or not 1 <= len(field_ids) <= 10_000 \
                or len({_identifier(f) for f in field_ids}) != len(field_ids):
            raise LifecycleError("expected a bounded list of distinct field identifiers")
        if any(ledger.withdrawn(f) for f in field_ids):
            raise LifecycleError("a withdrawn field cannot return in a new release")
        if sequence <= self._max_sequence.get(channel, 0):
            raise LifecycleError("sequence must increase")
        prior = self._current.get(channel)
        if prior is not None:
            self._releases[prior]["state"] = "superseded"
        self._max_sequence[channel] = sequence
        self._releases[release_id] = {"release_id": release_id, "channel": channel,
                                      "sequence": sequence, "state": "current",
                                      "payload_sha256": payload_sha256,
                                      "field_ids": frozenset(field_ids)}
        self._current[channel] = release_id
        self._log("promoted", release_id=release_id, channel=channel, superseded=prior)

    def mark(self, release_id: str, state: str, reason: str, ledger: WithdrawalLedger,
             field_ids: list | None = None) -> dict:
        """Mark a release faulty, withdrawn or legally restricted.

        Whole release (``field_ids`` is None): the release takes the new state.
        A current release leaves its channel, so the channel has no current
        release until a rollback or a new promotion. Withdrawal adds all of the
        release's fields to the ledger.

        Field subset (``field_ids`` given, withdrawn or legally_restricted
        only): only the listed fields go to the ledger. The release state and
        the channel pointer do not change, so ``servable_fields`` still returns
        the other fields. A field subset cannot be marked faulty.
        """
        if state not in _STICKY:
            raise LifecycleError("state must be faulty, withdrawn or legally_restricted")
        if type(reason) is not str or not 8 <= len(reason) <= 500:
            raise LifecycleError("expected a short reason")
        ledger = self._bound(ledger)
        record = self._releases.get(release_id)
        if record is None:
            raise LifecycleError("unknown release")
        if record["state"] == "legally_restricted" and state != "legally_restricted":
            raise LifecycleError("a stronger state cannot be lowered")
        if record["state"] == "withdrawn" and state == "faulty":
            raise LifecycleError("a stronger state cannot be lowered")
        fields = record["field_ids"]
        field_level = field_ids is not None
        if field_level:
            if state == "faulty":
                raise LifecycleError("only withdrawal can apply to a field subset")
            if type(field_ids) is not list or not 1 <= len(field_ids) <= 10_000:
                raise LifecycleError("expected a bounded list of field identifiers")
            selected = frozenset(_identifier(field_id) for field_id in field_ids)
            if len(selected) != len(field_ids) or not selected <= fields:
                raise LifecycleError("fields must belong to the release and be distinct")
            fields = selected
        was_current = self._current.get(record["channel"]) == release_id
        if not field_level:
            if was_current:
                del self._current[record["channel"]]
            record["state"] = state
        affected = [record["channel"]]
        withdrawn_field_ids: list[str] = []
        field_affected_channels: dict[str, list[str]] = {}
        channel_fields: dict[str, list[str]] = {record["channel"]: []}
        if state in ("withdrawn", "legally_restricted"):
            ledger.add(fields, state)
            withdrawn_field_ids = sorted(fields)
            channels_for = {
                field: {record["channel"]}
                for field in withdrawn_field_ids
            }
            for r in self._releases.values():
                for field in r["field_ids"] & fields:
                    channels_for[field].add(r["channel"])
            field_affected_channels = {
                field: sorted(channels_for[field])
                for field in withdrawn_field_ids
            }
            affected = sorted({ch for chs in field_affected_channels.values() for ch in chs})
            channel_fields = {
                ch: [field for field in withdrawn_field_ids if ch in field_affected_channels[field]]
                for ch in affected
            }
        channel_acknowledgements = {
            ch: {
                "duty": _ACK[state],
                "status": "pending",
                "acknowledged_by": [],
                "field_ids": channel_fields[ch],
            }
            for ch in affected
        }
        return self._log(
            "marked", release_id=release_id, state=state, reason=reason, field_level=field_level,
            affected_channels=affected, was_current=was_current,
            channel_cleared=was_current and not field_level,
            withdrawn_fields=len(withdrawn_field_ids),
            withdrawn_field_ids=withdrawn_field_ids,
            field_affected_channels=field_affected_channels,
            consumer_acknowledgement={"duty": _ACK[state], "status": "pending", "acknowledged_by": []},
            channel_acknowledgements=channel_acknowledgements)

    def rollback(self, channel: str, gates: Gates, ledger: WithdrawalLedger) -> dict:
        """Select the newest older release that is eligible now.

        Faulty, withdrawn and restricted releases are skipped. So is any release
        that fails the integrity check, loses its rights, or holds a withdrawn
        field. If none is eligible the channel keeps no current release.
        """
        _identifier(channel)
        if type(gates) is not Gates:
            raise LifecycleError("explicit gates are required")
        ledger = self._bound(ledger)
        if channel in self._current:
            raise LifecycleError("channel has a current release; mark it first")
        candidates = sorted((r for r in self._releases.values() if r["channel"] == channel),
                            key=lambda r: -r["sequence"])
        skipped = []
        for record in candidates:
            reason = self._ineligible(record, gates, ledger)
            if reason is not None:
                skipped.append({"release_id": record["release_id"], "reason": reason})
                continue
            record["state"] = "current"
            self._current[channel] = record["release_id"]
            self._log("rolled_back", channel=channel, release_id=record["release_id"], skipped=skipped,
                      consumer_acknowledgement={"duty": "required", "status": "pending", "acknowledged_by": []})
            return {"outcome": "rolled_back", "release_id": record["release_id"],
                    "skipped": copy.deepcopy(skipped)}
        self._log("rollback_no_eligible_release", channel=channel, skipped=skipped)
        return {"outcome": "no_eligible_release", "release_id": None,
                "skipped": copy.deepcopy(skipped)}

    @staticmethod
    def _ineligible(record: Mapping, gates: Gates, ledger: WithdrawalLedger) -> str | None:
        if record["state"] != "superseded":
            return "state_" + record["state"]
        if any(ledger.withdrawn(f) for f in record["field_ids"]):
            return "withdrawn_field"
        if not _gate(gates.integrity_ok, record["release_id"], record["payload_sha256"]):
            return "integrity_failed"
        if not _gate(gates.rights_eligible, record["release_id"],
                     tuple(sorted(record["field_ids"])), record["channel"]):
            return "rights_not_eligible"
        return None


def servable_fields(path: str, release: Mapping, ledger: WithdrawalLedger) -> frozenset:
    """Fields a serving path may return. One check for every path.

    Cache, archive, replay and consumer fallback get no softer rule than the
    current release. A release in a restricted state yields nothing. A
    withdrawn field is removed from any release that still lists it.
    """
    if path not in SERVING_PATHS:
        raise LifecycleError("unknown serving path")
    if release["state"] not in ("current", "superseded"):
        return frozenset()
    return frozenset(f for f in release["field_ids"] if not ledger.withdrawn(f))
