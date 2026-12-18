"""Offline, synthetic-only telemetry rules: safe alerts, label limits and budget gates.

This module exports no metrics, sends no alerts, reads no clock and calls no
service. It only validates caller-supplied values. It sets no service objective,
no cost ceiling and no cardinality number: the caller supplies each limit, and an
unknown limit fails closed. A passing check is not operational evidence.

Every count (an alert value, a budget value or a cardinality cap) has at most
MAX_COUNT_DIGITS decimal digits. This is a structural limit, not a service
target: it keeps every alert serializable. It uses the same value as
MAX_INTEGER_DIGITS in src/security/input_controls.py.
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
MAX_COUNT_DIGITS = 64  # Structural limit; same value as input_controls.MAX_INTEGER_DIGITS.
_COUNT_LIMIT = 10 ** MAX_COUNT_DIGITS
_SYNTHETIC = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]*\Z")


class TelemetryError(ValueError):
    """Unsafe or malformed telemetry input. Messages never repeat input values."""


def _synthetic(value):
    return type(value) is str and len(value) <= MAX_ID and _SYNTHETIC.fullmatch(value) is not None


def _count(value):
    # Compare against a precomputed bound; never convert a large int to text.
    return type(value) is int and 0 <= value < _COUNT_LIMIT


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
        raise TelemetryError("Value must be a non-negative exact integer within the digit limit")
    if type(ids) is not dict or any(type(k) is not str for k in ids):
        raise TelemetryError("Correlation IDs must be a mapping of known keys")
    return {"synthetic": True, "metric": metric, "severity": severity, "value": value,
            "correlation": correlation(**ids)}


@dataclass(frozen=True, slots=True)
class LabelSet:
    metric: str
    source_id: str
    outcome: str


def check_label_sets(label_sets, max_distinct):
    """Reject metric label sets that are unknown or exceed a supplied cardinality cap.

    The check covers one call only. It keeps no state, so it does not see label
    growth across calls; the caller must pass the full set to check.
    """
    if not _count(max_distinct) or max_distinct == 0:
        raise TelemetryError("A positive cardinality limit must be supplied")
    if type(label_sets) not in (list, tuple):
        raise TelemetryError("Label sets must be a list or tuple")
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
    Consumption above the MAX_COUNT_DIGITS structural limit is rejected.
    """
    if not _count(consumed):
        raise TelemetryError("Consumption must be a non-negative exact integer within the digit limit")
    if ceiling is None or not _count(ceiling) or ceiling == 0:
        return "pause"
    if degrade_at is not None and not _count(degrade_at):
        raise TelemetryError("Degrade threshold must be a non-negative exact integer within the digit limit")
    if degrade_at is not None and degrade_at > ceiling:
        raise TelemetryError("Degrade threshold must not exceed the ceiling")
    if consumed >= ceiling:
        return "pause"
    if degrade_at is not None and consumed >= degrade_at:
        return "degrade"
    return "ok"
