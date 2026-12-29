"""Offline intake for explicitly invented speed fixtures (Refs #217).

Only local fixture bytes enter this module. The acquisition gate's URL and
transport checks apply to outbound requests, so this path uses the bounded JSON
parser and a separately supplied, source- and material-scoped fixture grant.
The manual route uses the same validation and permission checks as fixture
intake. Neither route grants source rights or qualifies a speed comparison.
"""

from datetime import date
from decimal import Decimal
import re

from src.security.input_controls import UnsafeJSONError, parse_untrusted_json


_SCOPE_FIELDS = ("source_id", "material_id")
_FIXTURE_FIELDS = {"synthetic", *_SCOPE_FIELDS, "results"}
_PERMISSION_FIELDS = {"synthetic", *_SCOPE_FIELDS, "manual_only", "fields"}
_LABEL_FIELDS = ("model", "device", "compression", "software", "unit")
_DATE_FIELDS = ("measured_on", "source_as_of")
_ROW_FIELDS = {"record_id", "settings", "state", *_LABEL_FIELDS, *_DATE_FIELDS}
_REQUIRED_USES = ("retrieve", "retain")
_USES = {*_REQUIRED_USES, "display", "redistribute", "commercial_use", "derive"}
_SYNTHETIC_ID = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]*")


class SpeedIntakeError(ValueError):
    """Reject a fixture check with a fixed diagnostic."""


def _plain_object(value):
    return type(value) is dict and all(type(key) is str for key in value)


def _valid_date(value):
    if type(value) is not str or len(value) != 10:
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _synthetic_id(value):
    return type(value) is str and _SYNTHETIC_ID.fullmatch(value) is not None


def _text(value):
    return type(value) is str and bool(value.strip())


def _valid_row(row):
    if type(row) is not dict:
        return False
    state = row.get("state")
    if state == "measured":
        value = row.get("value")
        if row.keys() != _ROW_FIELDS | {"value"} or type(value) not in (int, Decimal) or value < 0:
            return False
    elif state == "absent":
        if row.keys() != _ROW_FIELDS | {"reason"} or not _text(row["reason"]):
            return False
    else:
        return False
    settings = row["settings"]
    return (
        _synthetic_id(row["record_id"])
        and all(_text(row[field]) for field in _LABEL_FIELDS)
        and all(_valid_date(row[field]) for field in _DATE_FIELDS)
        and type(settings) is dict
        and all(_text(key) and type(value) in (str, bool, int, Decimal, type(None))
                for key, value in settings.items())
    )


def _parse_fixture(payload):
    if type(payload) is not bytes:
        raise SpeedIntakeError("fixture_bytes_required")
    try:
        fixture = parse_untrusted_json(payload)
    except UnsafeJSONError:
        raise SpeedIntakeError("invalid_fixture_json") from None
    if (type(fixture) is not dict or fixture.keys() != _FIXTURE_FIELDS
            or fixture["synthetic"] is not True
            or not all(_synthetic_id(fixture[field]) for field in _SCOPE_FIELDS)
            or type(fixture["results"]) is not list or not fixture["results"]):
        raise SpeedIntakeError("invalid_synthetic_fixture")

    rows = {}
    paths = set(_SCOPE_FIELDS)
    for row in fixture["results"]:
        if not _valid_row(row):
            raise SpeedIntakeError("invalid_speed_result")
        record_id = row["record_id"]
        if record_id in rows:
            raise SpeedIntakeError("duplicate_record_id")
        rows[record_id] = row
        paths.update(row)
        paths.update(f"settings.{key}" for key in row["settings"])
    return fixture, rows, paths


def _require_permissions(permission, fixture, paths, route, uses):
    if (not _plain_object(permission) or permission.keys() != _PERMISSION_FIELDS
            or permission["synthetic"] is not True
            or not all(_synthetic_id(permission[field]) and permission[field] == fixture[field]
                       for field in _SCOPE_FIELDS)
            or type(permission["manual_only"]) is not bool
            or not _plain_object(permission["fields"])):
        raise SpeedIntakeError("invalid_synthetic_permission")
    if permission["manual_only"] and route != "manual":
        raise SpeedIntakeError("manual_route_required")

    for path in paths:
        decisions = permission["fields"].get(path)
        if not _plain_object(decisions):
            raise SpeedIntakeError("field_not_permitted")
        for use in uses:
            verdict = decisions.get(use)
            if type(verdict) is not str or verdict != "permit":
                raise SpeedIntakeError("field_not_permitted")


def _same_values(left, right):
    if type(left) is not type(right):
        return False
    if type(left) is dict:
        return left.keys() == right.keys() and all(
            _same_values(value, right[key]) for key, value in left.items()
        )
    if type(left) is Decimal:
        return left.as_tuple() == right.as_tuple()
    return left == right


def check_speed_fixture(
    payload: bytes,
    *,
    previous: bytes | None,
    checked_on: str,
    permission: dict | None,
    route: str,
    requested_uses: tuple[str, ...] = (),
) -> dict:
    """Check a synthetic speed fixture against the caller's approved fixture.

    Supply the current and prior fixtures as JSON bytes with synthetic, source_id,
    material_id and results fields. Supply the separate permission fixture with
    synthetic, matching source_id and material_id, manual_only and a fields map
    of exact field names to use decisions. Named settings require both the
    settings field and each exact settings.<name> path. Every field consulted
    needs explicit retrieve, retain and requested-use permits.

    Rows are matched by record ID. A change creates a proposal only, preserving
    source dates and exact decimal values. A check with no change records only
    the check date in its receipt. The caller retains the prior approved bytes.
    The function performs no file, network or publication operations.
    """
    if not _valid_date(checked_on):
        raise SpeedIntakeError("invalid_check_date")
    if type(route) is not str or route not in ("fixture", "manual"):
        raise SpeedIntakeError("invalid_intake_route")
    if type(requested_uses) is not tuple or any(
        type(use) is not str or use not in _USES for use in requested_uses
    ):
        raise SpeedIntakeError("invalid_requested_use")

    fixture, rows, paths = _parse_fixture(payload)
    prior_rows = None
    if previous is not None:
        prior, prior_rows, prior_paths = _parse_fixture(previous)
        if any(prior[field] != fixture[field] for field in _SCOPE_FIELDS):
            raise SpeedIntakeError("prior_fixture_scope_mismatch")
        paths.update(prior_paths)

    _require_permissions(permission, fixture, paths, route, {*_REQUIRED_USES, *requested_uses})
    receipt = {"checked_on": checked_on, "synthetic": True, "publication_eligible": False}
    if prior_rows is not None and _same_values(prior_rows, rows):
        return {**receipt, "status": "unchanged"}
    return {**receipt, "status": "review_proposal", "proposal": fixture}
