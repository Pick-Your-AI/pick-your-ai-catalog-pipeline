"""Offline, synthetic-only telemetry rules: safe alerts, label limits and budget gates.

This module exports no metrics, sends no alerts, reads no clock and calls no
service. It only validates caller-supplied values. It sets no service objective,
no cost ceiling and no cardinality number: the caller supplies each limit, and an
unknown limit fails closed. A passing check is not operational evidence.
"""
from dataclasses import dataclass
import re

METRICS = (
    "source_success", "source_lag", "rights_denials", "quarantine_count",
    "review_age", "publish_failures", "cost_units",
)
SEVERITIES = ("info", "warning", "page")
OUTCOMES = ("ok", "error", "denied", "quarantined", "paused")
CORRELATION_KEYS = ("run_id", "source_id", "candidate_id", "decision_id", "release_id")
MAX_ID = 256
_SYNTHETIC = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]*\Z")


class TelemetryError(ValueError):
    """Unsafe or malformed telemetry input. Messages never repeat input values."""


def _synthetic(value):
    return type(value) is str and len(value) <= MAX_ID and _SYNTHETIC.fullmatch(value) is not None


def _count(value):
    return type(value) is int and value >= 0


def correlation(**ids):
    """Return correlation IDs. Only known keys; every value a synthetic URN."""
    if not ids:
        raise TelemetryError("At least one correlation ID is required")
    for key, value in ids.items():
        if key not in CORRELATION_KEYS:
            raise TelemetryError("Unknown correlation key")
        if not _synthetic(value):
            raise TelemetryError("Correlation values must be reserved synthetic identities")
    return {key: ids[key] for key in CORRELATION_KEYS if key in ids}


def build_alert(metric, severity, value, ids):
    """Build an alert with only enumerated names, a count and correlation IDs.

    There is no free-text field, so a source payload or credential has no place
    to travel. Alert text must come from the runbook, keyed by metric name.
    """
    if metric not in METRICS:
        raise TelemetryError("Unknown metric")
    if severity not in SEVERITIES:
        raise TelemetryError("Unknown severity")
    if not _count(value):
        raise TelemetryError("Value must be a non-negative exact integer")
    return {"synthetic": True, "metric": metric, "severity": severity, "value": value,
            "correlation": correlation(**ids)}


@dataclass(frozen=True, slots=True)
class LabelSet:
    metric: str
    source_id: str
    outcome: str


def check_label_sets(label_sets, max_distinct):
    """Reject metric label sets that are unknown or exceed a supplied cardinality cap."""
    if not _count(max_distinct) or max_distinct == 0:
        raise TelemetryError("A positive cardinality limit must be supplied")
    seen = set()
    for item in label_sets:
        if type(item) is not LabelSet:
            raise TelemetryError("Expected an exact label set")
        if item.metric not in METRICS or item.outcome not in OUTCOMES:
            raise TelemetryError("Unknown metric or outcome label")
        if not _synthetic(item.source_id):
            raise TelemetryError("Source label must be a reserved synthetic identity")
        seen.add((item.metric, item.source_id, item.outcome))
        if len(seen) > max_distinct:
            raise TelemetryError("Cardinality limit exceeded")
    return len(seen)


def budget_action(consumed, ceiling, degrade_at=None):
    """Return ok, degrade or pause for one source budget.

    An unknown or invalid ceiling pauses. Reaching the ceiling pauses before any
    further consumption. The caller supplies all limits; none is built in.
    """
    if not _count(consumed):
        raise TelemetryError("Consumption must be a non-negative exact integer")
    if ceiling is None or not _count(ceiling) or ceiling == 0:
        return "pause"
    if degrade_at is not None and (not _count(degrade_at) or degrade_at > ceiling):
        raise TelemetryError("Degrade threshold must not exceed the ceiling")
    if consumed >= ceiling:
        return "pause"
    if degrade_at is not None and consumed >= degrade_at:
        return "degrade"
    return "ok"
