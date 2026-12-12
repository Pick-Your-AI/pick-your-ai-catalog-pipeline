"""Draft strict admission of one synthetic catalog record (CP-07.01).

Raw bytes are checked for duplicate keys, size, depth and number form BEFORE any
lossy decoding. The result is a structural report. It never says a record is
rights-cleared, accurate, reviewed or publishable. Rights and acceptance gates
are always reported as not evaluated here.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import json
import re
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator

from src.security.input_controls import UnsafeJSONError, parse_untrusted_json

REPORT_VERSION = "validation-report-draft-0.1.0"
SUPPORTED_WIRE_VERSION = "catalog-pipeline-draft-0.1.0"
MAX_FINDINGS = 25
MAX_BYTES = 262_144
GATES = ("schema", "semantic", "evidence", "rights", "acceptance")
_ROOT = Path(__file__).resolve().parents[2]


def _record_validator() -> Draft202012Validator:
    schema = json.loads((_ROOT / "schemas/v0.1/catalog-record.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def _instant(value: Any) -> datetime | None:
    if type(value) is not str or len(value) != 20 or not value.endswith("Z"):
        return None
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return None


def _has_number(value: Any) -> bool:
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, Decimal):
            return True
        if isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return False


def _has_control_text(value: Any) -> bool:
    # The draft record schema uses "$" in patterns, which also matches before a
    # final newline. Reject control characters in every string, key or value.
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            if any(ord(c) < 32 or 0x7F <= ord(c) <= 0x9F for c in item):
                return True
        elif isinstance(item, dict):
            stack.extend(item.keys())
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return False


def _finding(gate: str, code: str, path: str = "") -> dict[str, str]:
    # Codes and structural paths only. Submitted values are never echoed.
    return {"gate": gate, "code": code, "path": path}


def _schema_findings(record: Any) -> list[dict[str, str]]:
    errors = sorted(_record_validator().iter_errors(record), key=lambda e: (list(map(str, e.absolute_path)), e.validator))
    out = []
    for error in errors[:MAX_FINDINGS]:
        parts = [str(p) for p in error.absolute_path]
        out.append(_finding("schema", "schema_" + re.sub(r"(?<!^)(?=[A-Z])", "_", error.validator).lower(), "/" + "/".join(parts) if parts else ""))
    return out


def _semantic_findings(record: dict, as_of: datetime, known: Mapping | None) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    paths = [c["path"] for c in record["claims"]]
    if len(set(paths)) != len(paths):
        out.append(_finding("semantic", "duplicate_claim_path", "/claims"))
    ids = [record["id"]] + [c["id"] for c in record["claims"]]
    if len(set(ids)) != len(ids):
        out.append(_finding("semantic", "duplicate_identity", "/claims"))
    for i, claim in enumerate(record["claims"]):
        if claim["value_type"] == "decimal" and "unit" not in claim:
            out.append(_finding("semantic", "decimal_without_unit", f"/claims/{i}"))
        for j, source in enumerate(claim["sources"]):
            seen = _instant(source["observed_at"])
            where = f"/claims/{i}/sources/{j}/observed_at"
            if seen is None:
                out.append(_finding("semantic", "instant_not_utc_second", where))
            elif seen > as_of:
                out.append(_finding("semantic", "observed_after_as_of", where))
    for k, rel in enumerate(record["relationships"]):
        where = f"/relationships/{k}"
        if rel["target_id"] == record["id"]:
            out.append(_finding("semantic", "self_reference", where))
            continue
        if known is None:
            out.append(_finding("semantic", "target_unresolved_no_index", where))
            continue
        target = known.get(rel["target_id"])
        if target is None:
            out.append(_finding("semantic", "target_not_found", where))
            continue
        kind, revision = target
        if revision != rel["target_revision"]:
            out.append(_finding("semantic", "target_revision_mismatch", where))
        if rel["relation"] == "supersedes" and kind != record["entity_kind"]:
            out.append(_finding("semantic", "wrong_entity_kind", where))
        if rel["relation"] == "cites" and kind != "paper":
            out.append(_finding("semantic", "wrong_entity_kind", where))
    return out


def _evidence_findings(record: dict) -> list[dict[str, str]]:
    # Structure only: this does not grade, accept or verify any evidence.
    out = []
    for i, claim in enumerate(record["claims"]):
        evidence = claim["evidence"]
        if claim["value_type"] != "unknown" and not all(k in evidence for k in ("class", "confidence", "verification", "basis")):
            out.append(_finding("evidence", "evidence_fields_missing", f"/claims/{i}/evidence"))
    return out


def admit(raw: bytes, *, as_of: str, known: Mapping[str, tuple[str, int]] | None = None) -> dict:
    """Return a structural validation report for raw record bytes.

    `as_of` is a required UTC instant (YYYY-MM-DDTHH:MM:SSZ). `known` maps an
    entity ID to (entity_kind, revision); without it relationship targets stay
    unresolved and the semantic gate is not a pass. No exception is raised for
    hostile input; every rejection is a report.
    """
    if type(raw) is not bytes:
        raise TypeError("raw must be bytes")
    cutoff = _instant(as_of)
    if cutoff is None:
        raise ValueError("as_of must be a UTC instant such as 2026-01-01T00:00:00Z")
    findings: list[dict[str, str]] = []
    gates = {g: "not_evaluated" for g in GATES}
    record = None
    try:
        record = parse_untrusted_json(raw, max_bytes=MAX_BYTES)
    except UnsafeJSONError:
        findings.append(_finding("schema", "unsafe_json"))
    if record is not None:
        if _has_number(record):
            # Fractional or exponent numbers are never decoded as binary floats.
            findings.append(_finding("schema", "json_fraction_or_exponent_number"))
        elif _has_control_text(record):
            findings.append(_finding("schema", "control_character_in_text"))
        elif type(record) is dict and "schema_version" in record and record["schema_version"] != SUPPORTED_WIRE_VERSION:
            findings.append(_finding("schema", "unsupported_wire_version", "/schema_version"))
        else:
            findings.extend(_schema_findings(record))
    gates["schema"] = "fail" if findings else "pass"
    if gates["schema"] == "pass":
        sem = _semantic_findings(record, cutoff, known)
        findings.extend(sem)
        gates["semantic"] = "fail" if any(f["code"] != "target_unresolved_no_index" for f in sem) else (
            "unknown" if sem else "pass")
        ev = _evidence_findings(record)
        findings.extend(ev)
        gates["evidence"] = "fail" if ev else "pass"
    return {
        "schema_version": REPORT_VERSION,
        "synthetic": True,
        "catalog_authority": "none",
        "publication_eligible": False,
        "wire_version": SUPPORTED_WIRE_VERSION,
        "gates": gates,
        "structural_result": "pass" if all(gates[g] == "pass" for g in ("schema", "semantic", "evidence")) else "fail",
        "findings": findings[:MAX_FINDINGS],
        "findings_truncated": len(findings) > MAX_FINDINGS,
    }
