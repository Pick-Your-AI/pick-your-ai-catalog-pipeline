"""Draft strict admission of one synthetic catalog record (CP-07.01).

Raw bytes are checked for duplicate keys, size, depth and number form BEFORE any
lossy decoding. The result is a structural report. It never says a record is
rights-cleared, accurate, reviewed or publishable. Rights and acceptance gates
are always reported as not evaluated here.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker

from src.security.input_controls import UnsafeJSONError, parse_untrusted_json

REPORT_VERSION = "validation-report-draft-0.1.0"
SUPPORTED_WIRE_VERSION = "catalog-pipeline-draft-0.1.0"
MAX_FINDINGS = 25
MAX_BYTES = 262_144
GATES = ("schema", "semantic", "evidence", "rights", "acceptance")
_ROOT = Path(__file__).resolve().parents[2]
_UTC_SECOND = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
_URI_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*\Z")
_URI_FORBIDDEN = re.compile(r'[\x00-\x20\x7f-\x9f<>"{}|\\^`]')
_FORMAT_CHECKER = FormatChecker()


@_FORMAT_CHECKER.checks("uri")
def _valid_uri(value: Any) -> bool:
    if type(value) is not str or not value or _URI_FORBIDDEN.search(value) is not None:
        return False
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    if not parsed.scheme or _URI_SCHEME.fullmatch(parsed.scheme) is None:
        return False
    if parsed.scheme.lower() in ("http", "https"):
        try:
            _ = parsed.port
        except ValueError:
            return False
        return bool(parsed.netloc and parsed.hostname)
    return bool(parsed.netloc or parsed.path)


def _record_validator() -> Draft202012Validator:
    schema = json.loads((_ROOT / "schemas/v0.1/catalog-record.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=_FORMAT_CHECKER)


def _instant(value: Any) -> datetime | None:
    if type(value) is not str or _UTC_SECOND.fullmatch(value) is None:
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
    # Keep up to MAX_FINDINGS + 1 so callers can detect truncation beyond MAX_FINDINGS.
    for error in errors[: MAX_FINDINGS + 1]:
        parts = [str(p) for p in error.absolute_path]
        out.append(_finding("schema", "schema_" + re.sub(r"(?<!^)(?=[A-Z])", "_", error.validator).lower(), "/" + "/".join(parts) if parts else ""))
    return out


def _semantic_findings(record: dict, as_of: datetime, known: Mapping | None) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if known is not None and not isinstance(known, Mapping):
        out.append(_finding("semantic", "known_index_invalid", "/relationships"))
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
        if not isinstance(known, Mapping):
            continue
        target = known.get(rel["target_id"])
        if target is None:
            out.append(_finding("semantic", "target_not_found", where))
            continue
        if not (isinstance(target, tuple) and len(target) == 2 and type(target[0]) is str and type(target[1]) is int):
            out.append(_finding("semantic", "known_target_invalid", where))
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
    # Structure and synthetic-fixture rules only: never grades or accepts evidence.
    out = []
    synthetic = record.get("synthetic") is True
    for i, claim in enumerate(record["claims"]):
        evidence = claim["evidence"]
        where = f"/claims/{i}/evidence"
        if not evidence["basis"].strip():
            out.append(_finding("evidence", "evidence_basis_blank", f"{where}/basis"))
        if synthetic and evidence["verification"] == "independently_reproduced":
            out.append(_finding("evidence", "synthetic_claim_cannot_be_reproduced", f"{where}/verification"))
        elif not synthetic and evidence["verification"] == "independently_reproduced" and "receipt_ref" not in evidence:
            out.append(_finding("evidence", "reproduced_claim_missing_receipt", where))
        if synthetic and "receipt_ref" in evidence and not evidence["receipt_ref"].startswith("urn:pya:synthetic:"):
            out.append(_finding("evidence", "evidence_receipt_not_synthetic", f"{where}/receipt_ref"))
        if claim["value_type"] == "unknown" and evidence["confidence"] != "Unverified":
            out.append(_finding("evidence", "unknown_claim_must_be_unverified", f"{where}/confidence"))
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
    try:
        record = parse_untrusted_json(raw, max_bytes=MAX_BYTES)
    except UnsafeJSONError:
        findings.append(_finding("schema", "unsafe_json"))
    else:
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
