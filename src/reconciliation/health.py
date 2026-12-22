"""Offline source-health history over synthetic scan reports (CP-11.03).

This module reads an ordered list of reports from ``assess_scan()`` for one
source. It finds failures that repeat across scans, recovery after a failure,
and the last complete full window. It performs no IO, scheduling, retries,
persistence, rights checks, notification or publication.

Source health is separate from freshness policy (``src/freshness``). A health
state never makes a fact stale or current, and a failed or missing scan never
means that a record was deleted or withdrawn.
"""

from __future__ import annotations

from typing import Any

from src.reconciliation import (
    ReconciliationError,
    _REPORT_KEYS,
    _object,
    _synthetic,
    _validate_report,
)

_MAX_REPORTS = 64
_MODES = ("full", "incremental")
# Caller-selected bounds for "persistent". No universal value is approved.
_MIN_PERSISTENT_AFTER = 2
_MAX_PERSISTENT_AFTER = 20
_PERSISTENT_ACTIONS = {
    "parse_error": "repair_adapter_and_requalify_parser_before_resume",
    "broken_link": "review_source_locator_without_inferring_removal",
    "transport_error": "escalate_persistent_transport_failure",
}


def _report(report: Any) -> dict[str, Any]:
    # Validate exact built-in dict shape and str key types before reading any key.
    _object(report, _REPORT_KEYS, "health report")
    mode = report["mode"]
    if type(mode) is not str or mode not in _MODES:
        raise ReconciliationError("health: full or incremental report required")
    _validate_report(report, mode)
    return report


def assess_source_health(reports: list[dict[str, Any]], *,
                         persistent_after: int) -> dict[str, Any]:
    """Classify the health of one synthetic source from its scan history.

    ``reports`` is oldest first. The order is the caller's declaration; reports
    carry no execution time, so this function cannot prove the order.
    ``persistent_after`` is the number of consecutive scans with the same
    failure that the caller treats as persistent. It has no default because
    no source budget is approved.

    The returned resume cursor is a proposal only. It is never a committed
    checkpoint, and resuming still needs a current rights and quota check.
    """
    if (type(persistent_after) is not int
            or not _MIN_PERSISTENT_AFTER <= persistent_after <= _MAX_PERSISTENT_AFTER):
        raise ReconciliationError("persistent_after: integer outside allowed range")
    if type(reports) is not list or not 1 <= len(reports) <= _MAX_REPORTS:
        raise ReconciliationError("reports: nonempty bounded list required")
    history = [_report(report) for report in reports]
    source_id = _synthetic(history[0]["source_id"], "source_id")
    if any(report["source_id"] != source_id for report in history):
        raise ReconciliationError("health: every report must be for the same exact source")
    scan_ids = [report["scan_id"] for report in history]
    if len(set(scan_ids)) != len(scan_ids):
        raise ReconciliationError("health: each scan must appear once")

    latest = history[-1]
    failure = latest["failure"]
    streak = 0
    if failure is not None:
        for report in reversed(history):
            if report["failure"] != failure:
                break
            streak += 1

    last_complete = last_complete_full = None
    gap_open = False
    for index, report in enumerate(history):
        if report["window_complete"]:
            last_complete = index
            if report["mode"] == "full":
                last_complete_full = index
                if index < len(history) - 1:
                    gap_open = False
        elif index < len(history) - 1:
            gap_open = True

    persistent = failure is not None and failure != "quota_paused" and streak >= persistent_after
    if failure == "quota_paused":
        state, action = "quota_paused", "await_quota_reset_and_recheck_rights"
    elif persistent:
        state, action = "persistent_failure", _PERSISTENT_ACTIONS[failure]
    elif failure is not None:
        # Keep the per-scan retry budget result; it is not a cross-scan finding.
        state = "escalate" if latest["status"] == "escalate" else "degraded"
        action = latest["next_action"]
    elif not latest["window_complete"]:
        state, action = "partial", "resume_from_next_cursor_if_rights_allow"
    elif gap_open and latest["mode"] == "incremental":
        # An incremental window cannot show that the outage missed no events.
        state, action = "recovered", "run_complete_full_scan_to_close_gap_window"
    elif gap_open:
        state, action = "recovered", "review_observations_from_recovered_window"
    else:
        state, action = "healthy", "retain_observations_for_independent_review"

    count_changes = [report["scan_id"] for report in history if report["prior_count_changed"] is True]
    reasons = []
    if state != "healthy":
        reasons.append(state)
    if count_changes:
        reasons.append("record_count_changed")
    if last_complete_full is None:
        reasons.append("missing_full_baseline")
    return {
        "schema_version": latest["schema_version"],
        "synthetic": True,
        "publication_eligible": False,
        "source_id": source_id,
        "reports_seen": len(history),
        "latest_scan_id": latest["scan_id"],
        "state": state,
        "next_action": action,
        "failure": failure,
        "consecutive_failures": streak,
        "persistent_after": persistent_after,
        "persistent_failure": persistent,
        "last_complete_scan_id": None if last_complete is None else scan_ids[last_complete],
        "last_complete_full_scan_id": (None if last_complete_full is None
                                       else scan_ids[last_complete_full]),
        "scans_since_complete_full": (len(history) if last_complete_full is None
                                      else len(history) - 1 - last_complete_full),
        "resume_cursor": latest["resume_cursor"],
        "resume_cursor_committed": False,
        "count_change_scan_ids": count_changes,
        "health_review_required": bool(reasons),
        "review_reasons": reasons,
        "freshness_status_changed": False,
        "deletion_inferred": False,
        "withdrawal_inferred": False,
        "last_known_preserved": True,
    }
