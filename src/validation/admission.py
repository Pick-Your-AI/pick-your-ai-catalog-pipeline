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
import ipaddress
import json
import re
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from src.security.input_controls import UnsafeJSONError, parse_untrusted_json

REPORT_VERSION = "validation-report-draft-0.1.0"
SUPPORTED_WIRE_VERSION = "catalog-pipeline-draft-0.1.0"
MAX_FINDINGS = 25
MAX_BYTES = 262_144
GATES = ("schema", "semantic", "evidence", "rights", "acceptance")
_ROOT = Path(__file__).resolve().parents[2]
_UTC_SECOND = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
_URI_PCT = r"%[0-9A-Fa-f]{2}"
_URI_UNRESERVED = r"[A-Za-z0-9._~-]"
_URI_SUB_DELIMS = r"[!$&'()*+,;=]"
_URI_PCHAR = rf"(?:{_URI_UNRESERVED}|{_URI_PCT}|{_URI_SUB_DELIMS}|[:@])"
_URI_SCHEME = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*):(.*)\Z", re.DOTALL | re.ASCII)
_URI_USERINFO = re.compile(rf"(?:{_URI_UNRESERVED}|{_URI_PCT}|{_URI_SUB_DELIMS}|:)*\Z", re.ASCII)
_URI_REG_NAME = re.compile(rf"(?:{_URI_UNRESERVED}|{_URI_PCT}|{_URI_SUB_DELIMS})*\Z", re.ASCII)
_URI_IPV_FUTURE = re.compile(rf"v[0-9A-Fa-f]+\.(?:{_URI_UNRESERVED}|{_URI_SUB_DELIMS}|:)+\Z", re.ASCII)
_URI_IPV6_CHARS = re.compile(r"[0-9A-Fa-f:.]+\Z", re.ASCII)
_URI_PORT = re.compile(r"[0-9]*\Z", re.ASCII)
_URI_PATH_ABEMPTY = re.compile(rf"(?:/{_URI_PCHAR}*)*\Z", re.ASCII)
_URI_HIER_NO_AUTH = re.compile(
    rf"(?:/(?:{_URI_PCHAR}+(?:/{_URI_PCHAR}*)*)?|{_URI_PCHAR}+(?:/{_URI_PCHAR}*)*)?\Z",
    re.ASCII,
)
_URI_QUERY_OR_FRAGMENT = re.compile(rf"(?:{_URI_PCHAR}|[/?])*\Z", re.ASCII)
_FORMAT_CHECKER = FormatChecker()


def _valid_authority(authority: str) -> tuple[bool, str, str | None]:
    """Validate RFC 3986 authority and return (ok, host, port)."""
    if "@" in authority:
        userinfo, hostport = authority.split("@", 1)
        if _URI_USERINFO.fullmatch(userinfo) is None:
            return False, "", None
    else:
        hostport = authority

    if hostport.startswith("["):
        end = hostport.find("]")
        if end < 0:
            return False, "", None
        literal, tail = hostport[1:end], hostport[end + 1 :]
        if tail:
            if not tail.startswith(":") or _URI_PORT.fullmatch(tail[1:]) is None:
                return False, "", None
            port: str | None = tail[1:]
        else:
            port = None
        if _URI_IPV_FUTURE.fullmatch(literal) is None:
            if _URI_IPV6_CHARS.fullmatch(literal) is None:
                return False, "", None
            try:
                ipaddress.IPv6Address(literal)
            except ValueError:
                return False, "", None
        return True, hostport[: end + 1], port

    if ":" in hostport:
        host, port = hostport.split(":", 1)
        if _URI_PORT.fullmatch(port) is None:
            return False, "", None
    else:
        host, port = hostport, None
    if _URI_REG_NAME.fullmatch(host) is None:
        return False, "", None
    return True, host, port


@_FORMAT_CHECKER.checks("uri")
def _valid_uri(value: Any) -> bool:
    """Validate full RFC 3986 URI syntax, including percent-encoding and IP literals."""
    if type(value) is not str or not value or not value.isascii():
        return False
    match = _URI_SCHEME.fullmatch(value)
    if match is None:
        return False
    scheme, remainder = match.groups()
    if "#" in remainder:
        remainder, fragment = remainder.split("#", 1)
        if _URI_QUERY_OR_FRAGMENT.fullmatch(fragment) is None:
            return False
    if "?" in remainder:
        hier_part, query = remainder.split("?", 1)
        if _URI_QUERY_OR_FRAGMENT.fullmatch(query) is None:
            return False
    else:
        hier_part = remainder

    has_authority = hier_part.startswith("//")
    host = ""
    port: str | None = None
    if has_authority:
        auth_and_path = hier_part[2:]
        if "/" in auth_and_path:
            authority, rest_path = auth_and_path.split("/", 1)
            path = "/" + rest_path
        else:
            authority, path = auth_and_path, ""
        ok, host, port = _valid_authority(authority)
        if not ok or _URI_PATH_ABEMPTY.fullmatch(path) is None:
            return False
    elif _URI_HIER_NO_AUTH.fullmatch(hier_part) is None:
        return False

    if scheme.lower() in ("http", "https"):
        if not has_authority or not host:
            return False
        if port:
            digits = port.lstrip("0")
            if len(digits) > 5 or (len(digits) == 5 and digits > "65535"):
                return False
    return True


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
