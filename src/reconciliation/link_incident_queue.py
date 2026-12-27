"""Offline incident grouping, replay, and recovery queue for CP191-C (#194).

Extends the #192/#193 synthetic reachability vocabulary with #21 idempotent
job-ledger / checkpoint resume semantics and #38 deduplicated review-queue
entries. No live network IO, no clock reads, and no upstream mutations occur.
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone
import re
from typing import Any, Callable
from urllib.parse import urlsplit

from src.reconciliation.link_response import (
    RECEIPT_KEYS,
    REASONS,
    RESULTS,
    SCHEMA_VERSION as LINK_RESPONSE_SCHEMA_VERSION,
)

SCHEMA_VERSION = "link-incident-queue-draft-0.1.0"
INCIDENT_STATUSES = frozenset({"retrying", "review_needed", "recovered"})
QUEUE_STATUSES = frozenset({"open_review", "resolved_recovered"})

_SUCCESS_RESULTS = frozenset({"reachable", "moved"})
_REF_KEYS = frozenset({"source_id", "material_id", "record_id", "url", "source_revision", "observed_at"})
_URN = re.compile(r"^urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,140}$")
_TIME = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
_PATH = re.compile(r"^/[A-Za-z0-9._~/-]{1,170}$")
_FRAGMENT = re.compile(r"^[A-Za-z0-9._~-]{1,64}$")
_REVISION = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")


class LinkIncidentError(ValueError):
    """Fail-closed validation error for synthetic incident/replay inputs."""


def _require_urn(value: Any, field: str) -> str:
    if type(value) is not str or not _URN.fullmatch(value):
        raise LinkIncidentError(f"{field}: valid synthetic URN required")
    return value


def _require_utc(value: Any, field: str) -> str:
    if type(value) is not str or not _TIME.fullmatch(value):
        raise LinkIncidentError(f"{field}: whole-second UTC ISO-8601 timestamp required")
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise LinkIncidentError(f"{field}: invalid calendar timestamp") from exc
    return value


def _require_int(value: Any, field: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise LinkIncidentError(f"{field}: integer in [{low}, {high}] required")
    return value


def _validate_example_url(value: Any, field: str, *, allow_fragment: bool) -> tuple[str, str]:
    if type(value) is not str or len(value) > 260:
        raise LinkIncidentError(f"{field}: bounded string URL required")
    parts = urlsplit(value)
    if parts.scheme != "https" or parts.netloc != "example.invalid" or parts.username or parts.password:
        raise LinkIncidentError(f"{field}: must use https://example.invalid without credentials")
    if parts.query:
        raise LinkIncidentError(f"{field}: query parameters are disallowed in synthetic fixtures")
    if not _PATH.fullmatch(parts.path) or ".." in parts.path.split("/"):
        raise LinkIncidentError(f"{field}: invalid synthetic URL path")
    if parts.fragment:
        if not allow_fragment or not _FRAGMENT.fullmatch(parts.fragment):
            raise LinkIncidentError(f"{field}: invalid or disallowed URL fragment")
    base_url = f"https://example.invalid{parts.path}"
    return value, base_url


def _source_slug(source_id: str) -> str:
    return source_id.removeprefix("urn:pya:synthetic:")


def validate_references(references: Any) -> tuple[str, str, str, list[dict[str, str]]]:
    """Validate a nonempty list of #192 reference dicts sharing one target."""
    if type(references) is not list or not 1 <= len(references) <= 256:
        raise LinkIncidentError("references: bounded nonempty list required")
    validated: list[dict[str, str]] = []
    seen_records: set[str] = set()
    common_source: str | None = None
    common_material: str | None = None
    common_base_url: str | None = None

    for ref in references:
        if type(ref) is not dict or set(ref.keys()) != _REF_KEYS:
            raise LinkIncidentError("reference: exact dictionary with required keys expected")
        source_id = _require_urn(ref["source_id"], "reference.source_id")
        material_id = _require_urn(ref["material_id"], "reference.material_id")
        record_id = _require_urn(ref["record_id"], "reference.record_id")
        if record_id in seen_records:
            raise LinkIncidentError("reference.record_id: duplicate record_id in batch")
        seen_records.add(record_id)

        full_url, base_url = _validate_example_url(ref["url"], "reference.url", allow_fragment=True)
        rev = ref["source_revision"]
        if type(rev) is not str or not _REVISION.fullmatch(rev):
            raise LinkIncidentError("reference.source_revision: valid revision string required")
        observed_at = _require_utc(ref["observed_at"], "reference.observed_at")

        if common_source is None:
            common_source = source_id
            common_material = material_id
            common_base_url = base_url
        elif source_id != common_source or material_id != common_material or base_url != common_base_url:
            raise LinkIncidentError("references: all entries must share source_id, material_id, and base locator")

        validated.append({
            "source_id": source_id,
            "material_id": material_id,
            "record_id": record_id,
            "url": full_url,
            "source_revision": rev,
            "observed_at": observed_at,
        })

    assert common_source is not None and common_material is not None and common_base_url is not None
    validated.sort(key=lambda item: item["record_id"])
    return common_source, common_material, common_base_url, validated


def validate_receipt(receipt: Any, expected_base_url: str) -> dict[str, Any]:
    """Validate a #193 link_response receipt without mutating caller data."""
    if type(receipt) is not dict or set(receipt.keys()) != RECEIPT_KEYS:
        raise LinkIncidentError("receipt: exact link_response receipt dictionary expected")
    if receipt["schema_version"] != LINK_RESPONSE_SCHEMA_VERSION:
        raise LinkIncidentError("receipt.schema_version: unsupported schema_version")
    if receipt["synthetic"] is not True:
        raise LinkIncidentError("receipt.synthetic: must be True")
    if receipt["publication_eligible"] is not False or receipt["claim_confirmed"] is not False:
        raise LinkIncidentError("receipt: synthetic receipts cannot be publication_eligible or claim_confirmed")
    _require_urn(receipt["observation_id"], "receipt.observation_id")
    _require_utc(receipt["checked_at"], "receipt.checked_at")
    _, base_url = _validate_example_url(receipt["url"], "receipt.url", allow_fragment=False)
    if base_url != expected_base_url:
        raise LinkIncidentError("receipt.url: does not match references base locator")
    if type(receipt["result"]) is not str or receipt["result"] not in RESULTS:
        raise LinkIncidentError("receipt.result: unknown result class")
    if type(receipt["reason"]) is not str or receipt["reason"] not in REASONS:
        raise LinkIncidentError("receipt.reason: unknown reason code")
    if type(receipt["retry_eligible"]) is not bool or type(receipt["change_review_required"]) is not bool:
        raise LinkIncidentError("receipt: boolean flags required")
    return copy.deepcopy(receipt)


def validate_incident_policy(policy: Any) -> tuple[int, dict[str, int]]:
    """Validate default and per-source persistent-failure thresholds."""
    if type(policy) is not dict or not set(policy.keys()) <= {"default_failure_threshold", "per_source_thresholds"}:
        raise LinkIncidentError("policy: dictionary with valid threshold keys required")
    if "default_failure_threshold" not in policy:
        raise LinkIncidentError("policy.default_failure_threshold: required")
    default_threshold = _require_int(policy["default_failure_threshold"], "policy.default_failure_threshold", 1, 10)
    per_source: dict[str, int] = {}
    raw_per = policy.get("per_source_thresholds", {})
    if type(raw_per) is not dict:
        raise LinkIncidentError("policy.per_source_thresholds: dict required")
    for source_id, threshold in raw_per.items():
        _require_urn(source_id, "policy.per_source_thresholds key")
        per_source[source_id] = _require_int(threshold, f"policy.per_source_thresholds[{source_id}]", 1, 10)
    return default_threshold, per_source


class LinkIncidentQueue:
    """Offline #21 replay ledger + #38 deduplicated incident review queue."""

    def __init__(self, policy: dict[str, Any] | None = None) -> None:
        cfg = policy if policy is not None else {"default_failure_threshold": 3, "per_source_thresholds": {}}
        self._default_threshold, self._per_source_thresholds = validate_incident_policy(cfg)
        self._ledger: dict[tuple[str, str], dict[str, Any]] = {}
        self._incidents: dict[str, dict[str, Any]] = {}
        self._decision_queue: dict[str, dict[str, Any]] = {}
        self._last_success_by_source: dict[str, str] = {}
        self._batch_checkpoints: dict[str, set[str]] = {}
        self._prior_complete_summary: dict[str, Any] | None = None

    def _threshold_for(self, source_id: str) -> int:
        return self._per_source_thresholds.get(source_id, self._default_threshold)

    def _merge_records(self, existing: list[dict[str, str]], incoming: list[dict[str, str]]) -> list[dict[str, str]]:
        merged = {item["record_id"]: copy.deepcopy(item) for item in existing}
        for item in incoming:
            merged[item["record_id"]] = copy.deepcopy(item)
        return [merged[key] for key in sorted(merged)]

    def _upsert_queue_entry(self, incident: dict[str, Any], *, status: str, reason: str) -> dict[str, Any]:
        queue_entry_id = incident["queue_entry_id"]
        entry = {
            "schema_version": SCHEMA_VERSION,
            "synthetic": True,
            "publication_eligible": False,
            "claim_confirmed": False,
            "queue_entry_id": queue_entry_id,
            "incident_id": incident["incident_id"],
            "source_id": incident["source_id"],
            "url": incident["url"],
            "status": status,
            "reason": reason,
            "change_review_required": incident["change_review_required"],
            "last_successful_at": incident["last_successful_at"],
            "latest_checked_at": incident["latest_checked_at"],
            "recovered_at": incident["recovered_at"],
            "affected_records": copy.deepcopy(incident["affected_records"]),
        }
        self._decision_queue[queue_entry_id] = entry
        return copy.deepcopy(entry)

    def ingest_observation(
        self,
        source_id: str,
        receipt: dict[str, Any],
        references: list[dict[str, str]],
    ) -> dict[str, Any]:
        """Record one #193 receipt idempotently under the #21/#38 model."""
        _require_urn(source_id, "source_id")
        ref_source, material_id, base_url, validated_refs = validate_references(references)
        if ref_source != source_id:
            raise LinkIncidentError("source_id: does not match references source_id")
        clean_receipt = validate_receipt(receipt, base_url)
        obs_id = clean_receipt["observation_id"]
        ledger_key = (source_id, obs_id)

        fingerprint = {"receipt": clean_receipt, "references": validated_refs}
        if ledger_key in self._ledger:
            prior = self._ledger[ledger_key]
            if prior["fingerprint"] != fingerprint:
                raise LinkIncidentError(f"conflicting replay for ({source_id}, {obs_id})")
            replayed = copy.deepcopy(prior["outcome"])
            replayed["replayed"] = True
            return replayed

        checked_at = clean_receipt["checked_at"]
        result = clean_receipt["result"]
        reason = clean_receipt["reason"]
        slug = _source_slug(source_id)
        incident_id = f"urn:pya:synthetic:incident:{slug}"
        queue_entry_id = f"urn:pya:synthetic:queue:{slug}"
        existing_incident = self._incidents.get(source_id)
        queue_entry: dict[str, Any] | None = None

        stale_ignored = existing_incident is not None and checked_at < existing_incident["latest_checked_at"]

        if stale_ignored:
            if clean_receipt["change_review_required"]:
                existing_incident["change_review_required"] = True
                existing_incident["status"] = "review_needed"
                existing_incident["recovered_at"] = None
                existing_incident["affected_records"] = self._merge_records(
                    existing_incident["affected_records"], validated_refs
                )
                if obs_id not in existing_incident["observation_ids"]:
                    existing_incident["observation_ids"].append(obs_id)
                queue_entry = self._upsert_queue_entry(
                    existing_incident, status="open_review", reason="content_changed_review_required"
                )
            else:
                queue_entry = copy.deepcopy(self._decision_queue.get(queue_entry_id))
        elif result in _SUCCESS_RESULTS:
            self._last_success_by_source[source_id] = checked_at
            review_pending = clean_receipt["change_review_required"] or (
                existing_incident is not None and existing_incident["change_review_required"]
            )
            if review_pending:
                incident = existing_incident or {
                    "schema_version": SCHEMA_VERSION,
                    "synthetic": True,
                    "publication_eligible": False,
                    "claim_confirmed": False,
                    "incident_id": incident_id,
                    "queue_entry_id": queue_entry_id,
                    "source_id": source_id,
                    "material_id": material_id,
                    "url": base_url,
                    "status": "review_needed",
                    "consecutive_failures": 0,
                    "threshold": self._threshold_for(source_id),
                    "first_failed_at": None,
                    "latest_checked_at": checked_at,
                    "last_successful_at": checked_at,
                    "recovered_at": None,
                    "latest_result": result,
                    "latest_reason": reason,
                    "latest_retry_eligible": clean_receipt["retry_eligible"],
                    "change_review_required": True,
                    "affected_records": [],
                    "observation_ids": [],
                }
                incident["status"] = "review_needed"
                incident["consecutive_failures"] = 0
                incident["latest_checked_at"] = checked_at
                incident["last_successful_at"] = checked_at
                incident["recovered_at"] = None
                incident["latest_result"] = result
                incident["latest_reason"] = reason
                incident["latest_retry_eligible"] = clean_receipt["retry_eligible"]
                incident["change_review_required"] = True
                incident["affected_records"] = self._merge_records(incident["affected_records"], validated_refs)
                if obs_id not in incident["observation_ids"]:
                    incident["observation_ids"].append(obs_id)
                self._incidents[source_id] = incident
                queue_entry = self._upsert_queue_entry(
                    incident, status="open_review", reason="content_changed_review_required"
                )
            elif existing_incident is not None:
                existing_incident["status"] = "recovered"
                existing_incident["consecutive_failures"] = 0
                existing_incident["latest_checked_at"] = checked_at
                existing_incident["last_successful_at"] = checked_at
                existing_incident["recovered_at"] = checked_at
                existing_incident["latest_result"] = result
                existing_incident["latest_reason"] = reason
                existing_incident["latest_retry_eligible"] = clean_receipt["retry_eligible"]
                existing_incident["change_review_required"] = False
                existing_incident["affected_records"] = self._merge_records(
                    existing_incident["affected_records"], validated_refs
                )
                if obs_id not in existing_incident["observation_ids"]:
                    existing_incident["observation_ids"].append(obs_id)
                if queue_entry_id in self._decision_queue:
                    queue_entry = self._upsert_queue_entry(
                        existing_incident, status="resolved_recovered", reason=reason
                    )
        else:
            threshold = self._threshold_for(source_id)
            if existing_incident is None:
                incident = {
                    "schema_version": SCHEMA_VERSION,
                    "synthetic": True,
                    "publication_eligible": False,
                    "claim_confirmed": False,
                    "incident_id": incident_id,
                    "queue_entry_id": queue_entry_id,
                    "source_id": source_id,
                    "material_id": material_id,
                    "url": base_url,
                    "status": "retrying",
                    "consecutive_failures": 0,
                    "threshold": threshold,
                    "first_failed_at": checked_at,
                    "latest_checked_at": checked_at,
                    "last_successful_at": self._last_success_by_source.get(source_id),
                    "recovered_at": None,
                    "latest_result": result,
                    "latest_reason": reason,
                    "latest_retry_eligible": clean_receipt["retry_eligible"],
                    "change_review_required": clean_receipt["change_review_required"],
                    "affected_records": [],
                    "observation_ids": [],
                }
                self._incidents[source_id] = incident
            else:
                incident = existing_incident
                if incident["status"] == "recovered" or incident["first_failed_at"] is None:
                    incident["first_failed_at"] = checked_at
                    incident["recovered_at"] = None

            incident["consecutive_failures"] += 1
            incident["threshold"] = threshold
            incident["latest_checked_at"] = checked_at
            incident["latest_result"] = result
            incident["latest_reason"] = reason
            incident["latest_retry_eligible"] = clean_receipt["retry_eligible"]
            incident["change_review_required"] = incident["change_review_required"] or clean_receipt["change_review_required"]
            incident["affected_records"] = self._merge_records(incident["affected_records"], validated_refs)
            if obs_id not in incident["observation_ids"]:
                incident["observation_ids"].append(obs_id)

            if incident["change_review_required"]:
                incident["status"] = "review_needed"
                queue_entry = self._upsert_queue_entry(
                    incident, status="open_review", reason="content_changed_review_required"
                )
            elif not clean_receipt["retry_eligible"] or incident["consecutive_failures"] >= threshold:
                incident["status"] = "review_needed"
                queue_entry = self._upsert_queue_entry(incident, status="open_review", reason=reason)
            else:
                incident["status"] = "retrying"

        incident_snapshot = copy.deepcopy(self._incidents[source_id]) if source_id in self._incidents else None
        outcome = {
            "schema_version": SCHEMA_VERSION,
            "synthetic": True,
            "publication_eligible": False,
            "claim_confirmed": False,
            "replayed": False,
            "stale_ignored": stale_ignored,
            "source_id": source_id,
            "observation_id": obs_id,
            "incident": incident_snapshot,
            "queue_entry": queue_entry,
        }
        self._ledger[ledger_key] = {"fingerprint": fingerprint, "outcome": copy.deepcopy(outcome)}
        return outcome

    def resolve_change_review(self, source_id: str, *, reviewed_at: str) -> dict[str, Any]:
        """Explicitly resolve a pending #54 content-change review after human inspection."""
        _require_urn(source_id, "source_id")
        _require_utc(reviewed_at, "reviewed_at")
        incident = self._incidents.get(source_id)
        if incident is None:
            raise LinkIncidentError("incident: unknown source_id")
        if not incident["change_review_required"]:
            raise LinkIncidentError("incident: no pending change review")
        if reviewed_at < incident["latest_checked_at"]:
            raise LinkIncidentError("reviewed_at: cannot predate latest_checked_at")

        incident["change_review_required"] = False
        incident["latest_checked_at"] = reviewed_at
        if incident["consecutive_failures"] == 0:
            incident["status"] = "recovered"
            incident["recovered_at"] = reviewed_at
            queue_entry = self._upsert_queue_entry(
                incident, status="resolved_recovered", reason="change_review_approved"
            )
        elif not incident.get("latest_retry_eligible", True) or incident["consecutive_failures"] >= incident["threshold"]:
            incident["status"] = "review_needed"
            queue_entry = self._upsert_queue_entry(
                incident, status="open_review", reason=incident["latest_reason"]
            )
        else:
            incident["status"] = "retrying"
            self._decision_queue.pop(incident["queue_entry_id"], None)
            queue_entry = None

        return {
            "schema_version": SCHEMA_VERSION,
            "synthetic": True,
            "publication_eligible": False,
            "claim_confirmed": False,
            "source_id": source_id,
            "incident": copy.deepcopy(incident),
            "queue_entry": queue_entry,
        }

    def run_batch(
        self,
        batch_id: str,
        targets: list[dict[str, Any]],
        *,
        probe_fn: Callable[[dict[str, Any]], dict[str, Any]],
        max_probes: int | None = None,
    ) -> dict[str, Any]:
        """Run or resume a checkpointed synthetic batch without partial-summary overwrite."""
        _require_urn(batch_id, "batch_id")
        if type(targets) is not list or not 1 <= len(targets) <= 256:
            raise LinkIncidentError("targets: bounded nonempty list required")
        if max_probes is not None:
            _require_int(max_probes, "max_probes", 0, 256)

        completed = self._batch_checkpoints.setdefault(batch_id, set())
        seen_sources: set[str] = set()
        eligible_count = 0
        checked_now = 0
        skipped_checkpoint = 0
        deferred_count = 0
        inaccessible_count = 0
        remaining_count = 0

        for target in targets:
            if type(target) is not dict or "source_id" not in target or "eligible" not in target or "references" not in target:
                raise LinkIncidentError("target: source_id, eligible, and references required")
            source_id = _require_urn(target["source_id"], "target.source_id")
            if source_id in seen_sources:
                raise LinkIncidentError(f"duplicate source_id in batch: {source_id}")
            seen_sources.add(source_id)
            validate_references(target["references"])
            if type(target["eligible"]) is not bool:
                raise LinkIncidentError("target.eligible: boolean required")

            if not target["eligible"]:
                skip_reason = target.get("skip_reason", "deferred")
                if skip_reason == "inaccessible":
                    inaccessible_count += 1
                else:
                    deferred_count += 1
                continue

            eligible_count += 1
            if source_id in completed:
                skipped_checkpoint += 1
                continue

            if max_probes is not None and checked_now >= max_probes:
                remaining_count += 1
                continue

            receipt = probe_fn(copy.deepcopy(target))
            outcome = self.ingest_observation(source_id, receipt, target["references"])
            completed.add(source_id)
            checked_now += 1
            if outcome["incident"] and outcome["incident"]["latest_result"] == "denied":
                inaccessible_count += 1

        review_needed = sum(1 for inc in self._incidents.values() if inc["status"] == "review_needed")
        recovered = sum(1 for inc in self._incidents.values() if inc["status"] == "recovered")
        batch_complete = remaining_count == 0

        summary = {
            "schema_version": SCHEMA_VERSION,
            "synthetic": True,
            "publication_eligible": False,
            "claim_confirmed": False,
            "batch_id": batch_id,
            "batch_complete": batch_complete,
            "full_coverage_claimed": batch_complete,
            "counts": {
                "eligible": eligible_count,
                "checked_in_run": checked_now,
                "skipped_checkpoint": skipped_checkpoint,
                "remaining": remaining_count,
                "deferred": deferred_count,
                "inaccessible": inaccessible_count,
                "review_needed": review_needed,
                "recovered": recovered,
            },
        }
        if batch_complete:
            self._prior_complete_summary = copy.deepcopy(summary)
        summary["active_complete_summary"] = copy.deepcopy(self._prior_complete_summary)
        return summary

    def incidents(self) -> list[dict[str, Any]]:
        return [copy.deepcopy(self._incidents[k]) for k in sorted(self._incidents)]

    def decision_queue(self) -> list[dict[str, Any]]:
        return [copy.deepcopy(self._decision_queue[k]) for k in sorted(self._decision_queue)]

    def prior_complete_summary(self) -> dict[str, Any] | None:
        return copy.deepcopy(self._prior_complete_summary)
