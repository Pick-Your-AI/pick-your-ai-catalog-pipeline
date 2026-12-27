"""Draft conflict grouping and anomaly flags on synthetic claims (CP-07.03).

Nothing here chooses a correct value, adjudicates a conflict, grants rights or
publishes. Every output only routes claims to review. A missing threshold is an
explicit unknown, never a silent pass.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Context, Decimal, InvalidOperation, localcontext
import hashlib
import json
import re
from typing import Any, Mapping

VERSION = "conflict-draft-0.1.0"
FIELDS = ("price", "capability", "license", "identity", "measurement")
# Draft routing labels only. They name a kind of authority, not a person.
ROUTES = {
    "price": "price_semantics_authority",
    "capability": "claim_conflict_authority",
    "identity": "claim_conflict_authority",
    "measurement": "claim_conflict_authority",
    "license": "source_rights_authority",
}
MAX_CLAIMS = 1000
_ID = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,200}\Z")
_DECIMAL = re.compile(r"-?(0|[1-9][0-9]{0,30})(\.[0-9]{1,30})?\Z")
_TEXT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ /-]{0,63}\Z")
_EXACT_CONTEXT = Context(prec=200, Emin=-500, Emax=500)
_EXACT_CONTEXT.traps[InvalidOperation] = True


class AnomalyError(ValueError):
    """Malformed synthetic claim or threshold input. Messages never echo input."""


def _check_claim(claim: Any) -> dict:
    keys = {"claim_id", "subject_id", "field", "scope", "value", "unit", "currency",
            "source_id", "evidence_ref", "observed_at"}
    if type(claim) is not dict or set(claim) != keys:
        raise AnomalyError("Claim must be an object with the exact draft keys")
    for key in ("claim_id", "subject_id", "source_id", "evidence_ref"):
        if type(claim[key]) is not str or not _ID.match(claim[key]):
            raise AnomalyError("Identities must be synthetic")
    if claim["field"] not in FIELDS:
        raise AnomalyError("Unknown claim field")
    scope = claim["scope"]
    if type(scope) is not dict or len(scope) > 8 or any(
            type(k) is not str or type(v) is not str or not _TEXT.match(k) or not _TEXT.match(v)
            for k, v in scope.items()):
        raise AnomalyError("Scope must be a small map of plain text")
    for key in ("value",):
        if type(claim[key]) is not str or not claim[key] or len(claim[key]) > 128:
            raise AnomalyError("Value must be a bounded string; use 'unknown' for unknown")
    for key in ("unit", "currency"):
        if claim[key] is not None and (type(claim[key]) is not str or not _TEXT.match(claim[key])):
            raise AnomalyError("Unit and currency must be plain text or null")
    if type(claim["observed_at"]) is not str or not re.match(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z", claim["observed_at"]):
        raise AnomalyError("observed_at must be a UTC instant")
    try:
        datetime.strptime(claim["observed_at"], "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise AnomalyError("observed_at must be a UTC instant") from None
    if claim["field"] in ("price", "measurement") and claim["value"] != "unknown":
        if not _DECIMAL.match(claim["value"]):
            raise AnomalyError("Numeric values must be exact decimal strings")
    return claim


def _check_all(claims: Any) -> list[dict]:
    if type(claims) is not list or len(claims) > MAX_CLAIMS:
        raise AnomalyError("Expected a bounded list of claims")
    checked = [_check_claim(c) for c in claims]
    ids = [c["claim_id"] for c in checked]
    if len(set(ids)) != len(ids):
        raise AnomalyError("Duplicate claim identity")
    return checked


def _scope_key(scope: Mapping[str, str]) -> str:
    return json.dumps(sorted(scope.items()), separators=(",", ":"))


def _answer(claim: Mapping) -> tuple:
    value: Any = claim["value"]
    if claim["field"] in ("price", "measurement") and value != "unknown":
        value = ("decimal", _decimal(value))
    else:
        value = ("text", value)
    return (value, claim["unit"], claim["currency"])


def group_conflicts(claims: list[dict]) -> dict:
    """Group claims with the same subject, field and scope that disagree.

    Every candidate claim is kept. There is no winner, no vote and no
    "most likely" value: `resolution` is always null. The same subject and
    field in different scopes (version, region) are reported as `variations`,
    which are not alerts. An explicit "unknown" is its own candidate answer.
    """
    checked = _check_all(claims)
    groups: dict[tuple, list[dict]] = {}
    for claim in checked:
        groups.setdefault((claim["subject_id"], claim["field"], _scope_key(claim["scope"])), []).append(claim)
    conflicts = []
    by_subject_field: dict[tuple, set] = {}
    for (subject, field, scope_key), members in sorted(groups.items()):
        answers = {_answer(m) for m in members}
        by_subject_field.setdefault((subject, field), set()).add((scope_key, frozenset(answers)))
        if len(answers) > 1:
            digest = hashlib.sha256(f"{subject}|{field}|{scope_key}".encode()).hexdigest()[:16]
            conflicts.append({
                "schema_version": VERSION, "synthetic": True, "publication_eligible": False,
                "conflict_id": f"urn:pya:synthetic:conflict:{digest}",
                "subject_id": subject, "field": field, "scope": dict(members[0]["scope"]),
                "status": "unadjudicated", "resolution": None, "selection_method": "none",
                "route": ROUTES[field],
                "distinct_answers": len(answers),
                "candidates": [dict(m) for m in sorted(members, key=lambda m: m["claim_id"])],
            })
    variations = [{"subject_id": s, "field": f, "scopes": sorted(k for k, _ in scopes)}
                  for (s, f), scopes in sorted(by_subject_field.items())
                  if len(scopes) > 1 and len({a for _, a in scopes}) > 1]
    return {"conflicts": conflicts, "variations": variations}


def _decimal(text: str) -> Decimal:
    try:
        return Decimal(text)
    except InvalidOperation:
        raise AnomalyError("Invalid decimal") from None


def _validate_threshold_entry(entry: Any) -> Mapping[str, str]:
    if type(entry) is not dict or set(entry) - {"max_ratio", "min", "max"}:
        raise AnomalyError("Threshold entry has unknown keys")
    for value in entry.values():
        if type(value) is not str or not _DECIMAL.match(value):
            raise AnomalyError("Thresholds must be decimal strings")
    if "max_ratio" in entry and _decimal(entry["max_ratio"]) < Decimal("1"):
        raise AnomalyError("Threshold max_ratio must be at least 1")
    if "min" in entry and "max" in entry and _decimal(entry["min"]) > _decimal(entry["max"]):
        raise AnomalyError("Threshold min must not exceed max")
    return entry


def _threshold(thresholds: Mapping, source_id: str, field: str) -> Mapping | None:
    entry = thresholds.get(f"{source_id}|{field}")
    if entry is None:
        return None
    return _validate_threshold_entry(entry)


def _group_snapshot(claims: list[dict]) -> dict[tuple, list[dict]]:
    grouped: dict[tuple, list[dict]] = {}
    for claim in claims:
        key = (claim["source_id"], claim["subject_id"], claim["field"], _scope_key(claim["scope"]))
        grouped.setdefault(key, []).append(claim)
    for rows in grouped.values():
        rows.sort(key=lambda c: c["claim_id"])
    return grouped


def detect(previous: list[dict], current: list[dict], thresholds: Mapping[str, Mapping[str, str]]) -> list[dict]:
    """Flag material changes between two synthetic claim lists for review.

    `thresholds` maps "<source_id>|<field>" to optional `max_ratio` (>= 1, price
    ratio in either direction) and `min`/`max` (plausible measurement range with
    `min <= max`). There are no defaults. Disappearance, duplicate same-source
    keys in a snapshot (`ambiguous_claim`), and license/identity/capability value
    changes are always flagged. A price or measurement rule without a configured
    threshold gives `threshold_status: missing`, which still routes to review.
    """
    if type(thresholds) is not dict:
        raise AnomalyError("Thresholds must be an object")
    for th_key, th_entry in thresholds.items():
        if type(th_key) is not str:
            raise AnomalyError("Threshold keys must be strings")
        _validate_threshold_entry(th_entry)
    old = _group_snapshot(_check_all(previous))
    new = _group_snapshot(_check_all(current))
    flags = []

    def flag(kind, claim, extra=None, status="not_needed"):
        flags.append({"kind": kind, "subject_id": claim["subject_id"], "field": claim["field"],
                      "source_id": claim["source_id"], "claim_id": claim["claim_id"],
                      "threshold_status": status, "action": "route_to_review",
                      "route": ROUTES[claim["field"]], **(extra or {})})

    for key in sorted(set(old) | set(new)):
        before_rows = old.get(key, [])
        after_rows = new.get(key, [])
        if len(before_rows) > 1 or len(after_rows) > 1:
            flag("ambiguous_claim", (after_rows or before_rows)[0])
            if before_rows and not after_rows:
                flag("disappeared", before_rows[0])
            continue
        if not before_rows:
            continue
        if not after_rows:
            flag("disappeared", before_rows[0])
            continue
        before, after = before_rows[0], after_rows[0]
        if _answer(before) == _answer(after):
            continue
        field = before["field"]
        if field == "price":
            if (before["value"] == "unknown") != (after["value"] == "unknown"):
                flag("price_became_or_left_unknown", after)
            elif (before["unit"], before["currency"]) != (after["unit"], after["currency"]):
                flag("meter_or_currency_changed", after)
            else:
                limit = _threshold(thresholds, key[0], "price")
                if limit is None or "max_ratio" not in limit:
                    flag("price_changed", after, status="missing")
                else:
                    base, now = _decimal(before["value"]), _decimal(after["value"])
                    with localcontext(_EXACT_CONTEXT):
                        max_ratio = _decimal(limit["max_ratio"])
                        ratio_ok = (
                            base > 0
                            and now > 0
                            and now <= base * max_ratio
                            and base <= now * max_ratio
                        )
                    if not ratio_ok:
                        flag("price_jump", after, status="configured")
        elif field == "measurement":
            if (before["value"] == "unknown") != (after["value"] == "unknown"):
                flag("measurement_became_or_left_unknown", after)
            elif before["unit"] != after["unit"]:
                flag("measurement_unit_changed", after)
        elif field == "license":
            flag("license_changed", after)
        elif field in ("identity", "capability"):
            flag(f"{field}_changed", after)
    for key in sorted(new):
        for claim in new[key]:
            if claim["field"] == "measurement" and claim["value"] != "unknown":
                limit = _threshold(thresholds, key[0], "measurement")
                if limit is None or not ({"min", "max"} <= set(limit)):
                    flag("measurement_unchecked", claim, status="missing")
                elif not _decimal(limit["min"]) <= _decimal(claim["value"]) <= _decimal(limit["max"]):
                    flag("implausible_measurement", claim, status="configured")
    return flags


def evaluate(histories: list[dict], thresholds: Mapping) -> dict:
    """Count missed material changes and noisy alerts on labeled synthetic histories.

    Each history is `{"name", "previous", "current", "material": bool}`.
    Any flag counts as an alert, including a "missing threshold" flag. Those
    are also counted separately so an unset threshold cannot hide as a pass.
    """
    result = {"histories": 0, "true_alerts": 0, "missed": 0, "noisy": 0,
              "correctly_quiet": 0, "missing_threshold_reviews": 0, "missed_names": [], "noisy_names": []}
    for item in histories:
        flags = detect(item["previous"], item["current"], thresholds)
        configured = [f for f in flags if f["threshold_status"] != "missing"]
        result["histories"] += 1
        result["missing_threshold_reviews"] += len(flags) - len(configured)
        alerted = bool(flags)
        if item["material"] and alerted:
            result["true_alerts"] += 1
        elif item["material"]:
            result["missed"] += 1
            result["missed_names"].append(item["name"])
        elif alerted:
            result["noisy"] += 1
            result["noisy_names"].append(item["name"])
        else:
            result["correctly_quiet"] += 1
    return result
