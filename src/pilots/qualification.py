"""Bounded-pilot qualification checklist for CP-16.01 and CP-16.02 (offline).

``qualify`` takes one pilot candidate record and reports, gate by gate, what
is still missing before the candidate could enter a bounded pilot. It does not
select a pilot, grant a right, record a review or accept an artifact. It never
gives publication authority.

Gates, in report order:

1. ``shape``: the candidate record is well formed.
2. ``selection_decision``: decision D-009 is accepted and names this exact
   candidate, revision and pilot slot.
3. ``slot_domain``: the domain fits the slot. A non-model pilot is never forced
   into the model slot.
4. ``source_exclusion``: no source is under a standing exclusion.
5. ``provenance_pin``: every source is pinned to an exact revision or digest
   with a stable locator and an access time, and every field names only
   pinned sources.
6. ``field_rights``: every requested operation for every field has a permit
   with a decision reference from an injected source-use check.
7. ``review``: an injected review check reports ``accepted`` for this exact
   candidate revision.
8. ``consumer_acceptance``: an injected receiving check reports acceptance of
   this exact artifact digest.

An unavailable check is ``unknown``, which is never ``met``. Reason codes are
fixed text with indexes. They never repeat caller text. A synthetic candidate
can at most reach ``synthetic_rehearsal_gates_met``. A synthetic decision,
permit, review or receipt never satisfies a gate for a non-synthetic candidate.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
DECISION_REGISTER_PATH = ROOT / "planning" / "decision-register.json"

PILOT_DECISION_ID = "D-009"
# [gap] The register has no defined status value for a newly accepted
# decision. Only this exact value passes; any other value fails closed.
ACCEPTED_DECISION_STATUS = "Accepted"

# Operation names match the draft source-use evaluator (CP-03.01, PR #135).
OPERATIONS = (
    "retrieve", "store", "internal_use", "commercial_display", "cache", "export", "redistribute",
)
PUBLICATION_OPERATIONS = frozenset({"commercial_display", "export", "redistribute"})

SLOTS = {
    "model_offering": ("CP-16.01", frozenset({"model_provider"})),
    "non_model": ("CP-16.02", frozenset({"hardware_runtime", "agent_tool"})),
}

# Research publication-eligibility handoff: GPUs.io retrieval, display and
# export are excluded for this product. Same identity as the draft registry.
BUILT_IN_EXCLUDED_SOURCES = frozenset({"urn:pya:source:gpus-io"})

GATES = (
    "shape", "selection_decision", "slot_domain", "source_exclusion",
    "provenance_pin", "field_rights", "review", "consumer_acceptance",
)

# Roles come from docs/GOVERNANCE.md and the D-009 register record. They name
# who acts; they do not appoint anyone.
RESPONSIBLE_ROLE = {
    "shape": "Contributor",
    "selection_decision": "Relevant domain owner, source-rights decision maker and website receiving owner (D-009)",
    "slot_domain": "Research/domain owner",
    "source_exclusion": "Source-rights decision maker",
    "provenance_pin": "Pipeline maintainer",
    "field_rights": "Source-rights decision maker",
    "review": "Independent reviewer (CP-08)",
    "consumer_acceptance": "Receiving consumer",
}
NEXT_ACTION = {
    "shape": "correct_candidate_record",
    "selection_decision": "record_pilot_selection_decision",
    "slot_domain": "choose_matching_slot_or_domain",
    "source_exclusion": "remove_excluded_source",
    "provenance_pin": "pin_source_revision_and_locator",
    "field_rights": "obtain_source_use_decision_per_field_and_operation",
    "review": "complete_independent_review",
    "consumer_acceptance": "obtain_receiving_owner_acceptance",
}

SYNTHETIC_PREFIX = "urn:pya:synthetic:"
_SYNTHETIC_ID = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]*\Z")
_REVISION = re.compile(r"(?:[0-9a-f]{40}|sha256:[0-9a-f]{64})\Z")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
_COMMIT_HEX = re.compile(r"[0-9a-fA-F]{40}\Z")
_ISO_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})\Z",
    re.ASCII,
)
_CONSUMER = re.compile(r"[a-z][a-z0-9-]{0,63}\Z")
_MAX_TEXT = 512
_MAX_SOURCES = 16
_MAX_FIELDS = 256

_CANDIDATE_KEYS = frozenset({
    "candidate_id", "revision", "synthetic", "slot", "domain", "product_id", "as_of",
    "sources", "fields", "artifact_digest", "consumer",
})
_SOURCE_KEYS = frozenset({"source_id", "material_id", "locator", "pinned_revision", "accessed_at"})
_FIELD_KEYS = frozenset({"path", "sources", "operations", "withheld"})
_REF_KEYS = frozenset({"source_id", "material_id"})


@dataclass(frozen=True, slots=True)
class GateResult:
    gate: str
    status: str  # met, unmet, unknown or not_evaluated
    reasons: tuple[str, ...]
    responsible_role: str
    next_action: str | None


@dataclass(frozen=True, slots=True)
class QualificationReport:
    candidate_id: str | None
    revision: int | None
    slot: str | None
    work_package: str | None
    synthetic: bool | None
    outcome: str  # not_qualified, synthetic_rehearsal_gates_met or all_gates_met
    gates: tuple[GateResult, ...]
    withheld_field_indexes: tuple[int, ...]
    publication_authority: bool = False

    @property
    def open_gates(self):
        return tuple(g.gate for g in self.gates if g.status != "met")

    def as_document(self):
        return {
            "candidate_id": self.candidate_id,
            "revision": self.revision,
            "slot": self.slot,
            "work_package": self.work_package,
            "synthetic": self.synthetic,
            "outcome": self.outcome,
            "publication_authority": False,
            "withheld_field_indexes": list(self.withheld_field_indexes),
            "gates": [
                {"gate": g.gate, "status": g.status, "reasons": list(g.reasons),
                 "responsible_role": g.responsible_role, "next_action": g.next_action}
                for g in self.gates
            ],
        }


def _plain(value):
    return json.loads(json.dumps(value, allow_nan=False))


def _text(value, limit=_MAX_TEXT):
    return (type(value) is str and 0 < len(value) <= limit
            and value.isprintable() and value == value.strip())


def _time(value):
    if (type(value) is not str or len(value) > 40 or not value.endswith("Z")
            or not _ISO_TIMESTAMP.fullmatch(value)):
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc)


def _is_synthetic_ref(value):
    if type(value) in (tuple, list) and value:
        value = value[0]
    return type(value) is not str or value.startswith(SYNTHETIC_PREFIX)


def _add_synthetic_mismatch(errors):
    if "synthetic_identity_flag_mismatch" not in errors:
        errors.append("synthetic_identity_flag_mismatch")


def _has_synthetic_text(value, depth=0):
    if depth > 32:
        return True
    if type(value) is str:
        return SYNTHETIC_PREFIX in value
    if type(value) in (list, tuple):
        return any(_has_synthetic_text(item, depth + 1) for item in value)
    if type(value) is dict:
        return any(_has_synthetic_text(k, depth + 1) or _has_synthetic_text(v, depth + 1)
                   for k, v in value.items())
    return SYNTHETIC_PREFIX in str(value)


def _receipt_url(value):
    if not _text(value, 2048) or any(ch.isspace() for ch in value):
        return False
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError:
        return False
    return (parts.scheme == "https" and bool(parts.hostname)
            and parts.username is None and parts.password is None)


def _receipt_timestamp(value):
    if type(value) is not str or not _ISO_TIMESTAMP.fullmatch(value):
        return False
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).utcoffset() is not None
    except ValueError:
        return False


def _valid_evidence_entry(entry, *, synthetic_candidate):
    if type(entry) is dict:
        return (
            _text(entry.get("reviewer"), 256)
            and _text(entry.get("scope"), 256)
            and _receipt_url(entry.get("url"))
            and type(entry.get("reviewed_commit")) is str
            and _COMMIT_HEX.fullmatch(entry["reviewed_commit"]) is not None
            and _receipt_timestamp(entry.get("submitted_at"))
            and type(entry.get("synthetic")) is bool
        )
    if synthetic_candidate:
        return _text(entry, 256)
    return False


def _gate(gate, status, reasons=()):
    return GateResult(gate, status, tuple(reasons), RESPONSIBLE_ROLE[gate],
                      None if status == "met" else NEXT_ACTION[gate])


def _from_reasons(gate, reasons):
    return _gate(gate, "unmet" if reasons else "met", reasons)


def _shape_errors(c):
    if type(c) is not dict or set(c) != _CANDIDATE_KEYS:
        return ["candidate_keys_invalid"]
    errors = []
    if type(c["synthetic"]) is not bool:
        return ["synthetic_flag_invalid"]
    if not _text(c["candidate_id"], 256):
        errors.append("candidate_id_invalid")
    elif c["synthetic"] and not _SYNTHETIC_ID.fullmatch(c["candidate_id"]):
        errors.append("synthetic_candidate_id_not_reserved")
    elif not c["synthetic"] and c["candidate_id"].startswith(SYNTHETIC_PREFIX):
        _add_synthetic_mismatch(errors)
    if type(c["revision"]) is not int or not 1 <= c["revision"] <= 2**31:
        errors.append("revision_invalid")
    if type(c["slot"]) is not str or c["slot"] not in SLOTS:
        errors.append("slot_unknown")
    if not _text(c["domain"], 64):
        errors.append("domain_invalid")
    if not _text(c["product_id"], 256):
        errors.append("product_id_invalid")
    elif not c["synthetic"] and c["product_id"].startswith(SYNTHETIC_PREFIX):
        _add_synthetic_mismatch(errors)
    if _time(c["as_of"]) is None:
        errors.append("as_of_invalid")
    if c["artifact_digest"] is not None and not (
            type(c["artifact_digest"]) is str and _DIGEST.fullmatch(c["artifact_digest"])):
        errors.append("artifact_digest_invalid")
    if type(c["consumer"]) is not str or not _CONSUMER.fullmatch(c["consumer"]):
        errors.append("consumer_invalid")

    sources = c["sources"]
    if type(sources) is not list or not 1 <= len(sources) <= _MAX_SOURCES:
        errors.append("sources_invalid")
    else:
        seen = set()
        for i, s in enumerate(sources):
            if type(s) is not dict or set(s) != _SOURCE_KEYS or not all(
                    type(s[k]) is str and len(s[k]) <= _MAX_TEXT for k in _SOURCE_KEYS):
                errors.append(f"source[{i}]:shape_invalid")
                continue
            if not (_text(s["source_id"], 256) and _text(s["material_id"], 256)):
                errors.append(f"source[{i}]:identity_invalid")
                continue
            if not c["synthetic"] and (
                    s["source_id"].startswith(SYNTHETIC_PREFIX)
                    or s["material_id"].startswith(SYNTHETIC_PREFIX)):
                _add_synthetic_mismatch(errors)
            key = (s["source_id"], s["material_id"])
            if key in seen:
                errors.append(f"source[{i}]:duplicate")
            seen.add(key)

    fields = c["fields"]
    if type(fields) is not list or not 1 <= len(fields) <= _MAX_FIELDS:
        errors.append("fields_invalid")
        return errors
    paths = set()
    for j, f in enumerate(fields):
        if type(f) is not dict or set(f) != _FIELD_KEYS or type(f["withheld"]) is not bool:
            errors.append(f"field[{j}]:shape_invalid")
            continue
        if not _text(f["path"], 256) or "*" in f["path"]:
            errors.append(f"field[{j}]:path_invalid")
        elif f["path"] in paths:
            errors.append(f"field[{j}]:duplicate_path")
        else:
            paths.add(f["path"])
        ops = f["operations"]
        if (type(ops) is not list or not ops or len(ops) != len(set(map(str, ops)))
                or any(type(op) is not str or op not in OPERATIONS for op in ops)):
            errors.append(f"field[{j}]:operations_invalid")
        elif f["withheld"] and PUBLICATION_OPERATIONS.intersection(ops):
            errors.append(f"field[{j}]:withheld_field_requests_publication")
        refs = f["sources"]
        if type(refs) is not list or len(refs) > _MAX_SOURCES or any(
                type(r) is not dict or set(r) != _REF_KEYS
                or not (_text(r["source_id"], 256) and _text(r["material_id"], 256))
                for r in refs):
            errors.append(f"field[{j}]:sources_invalid")
        else:
            if len({(r["source_id"], r["material_id"]) for r in refs}) != len(refs):
                errors.append(f"field[{j}]:duplicate_source")
            if not c["synthetic"] and any(
                    r["source_id"].startswith(SYNTHETIC_PREFIX)
                    or r["material_id"].startswith(SYNTHETIC_PREFIX) for r in refs):
                _add_synthetic_mismatch(errors)
    return errors


def _selection_gate(c, register):
    gate = "selection_decision"
    if type(register) is not dict or type(register.get("decisions")) is not list:
        return _gate(gate, "unmet", ["decision_register_invalid"])
    matches = [d for d in register["decisions"]
               if type(d) is dict and d.get("id") == PILOT_DECISION_ID]
    if len(matches) != 1:
        return _gate(gate, "unmet", ["decision_missing" if not matches else "decision_duplicated"])
    record = matches[0]
    reasons = []
    status = record.get("status")
    if status == "Awaiting decision":
        reasons.append("decision_awaiting")
    elif status != ACCEPTED_DECISION_STATUS:
        reasons.append("decision_not_accepted")
    approvers = record.get("actual_approvers")
    accepted_by = record.get("accepted_by")
    evidence = record.get("evidence")
    if not (type(approvers) is list and approvers and all(_text(x, 256) for x in approvers)
            and type(accepted_by) is list and accepted_by
            and all(_text(x, 256) for x in accepted_by)):
        reasons.append("decision_approvers_missing")
    if not (type(evidence) is list and evidence and all(
            _valid_evidence_entry(entry, synthetic_candidate=c["synthetic"])
            for entry in evidence)):
        reasons.append("decision_evidence_missing")
    if not c["synthetic"]:
        has_synthetic_evidence = type(evidence) is list and any(
            type(entry) is dict and entry.get("synthetic") is not False
            for entry in evidence)
        if (register.get("synthetic") not in (None, False)
                or record.get("synthetic") not in (None, False)
                or has_synthetic_evidence
                or _has_synthetic_text(record)):
            reasons.append("synthetic_decision_for_real_candidate")
    # [gap] The register does not yet have a field that names the selected
    # candidates. This gate needs the accepted D-009 record to list each exact
    # candidate_id, revision and slot under "selected_pilots".
    selected = record.get("selected_pilots")
    if type(selected) is not list:
        reasons.append("decision_scope_unrecorded")
    elif not any(type(s) is dict and s.get("candidate_id") == c["candidate_id"]
                 and type(s.get("revision")) is int and s.get("revision") == c["revision"]
                 and s.get("slot") == c["slot"] for s in selected):
        reasons.append("candidate_not_selected")
    return _from_reasons(gate, reasons)


def _slot_gate(c):
    allowed = SLOTS[c["slot"]][1]
    return _from_reasons("slot_domain", [] if c["domain"] in allowed else ["slot_domain_mismatch"])


def _exclusion_gate(c, excluded):
    reasons = [f"source[{i}]:source_excluded" for i, s in enumerate(c["sources"])
               if s["source_id"] in excluded]
    reasons += [f"field[{j}]:source_excluded" for j, f in enumerate(c["fields"])
                if any(r["source_id"] in excluded for r in f["sources"])]
    return _from_reasons("source_exclusion", reasons)


def _locator_stable(value):
    if not value.isprintable() or any(ch.isspace() for ch in value):
        return False
    try:
        parts = urlsplit(value)
        _ = parts.port
        return (parts.scheme == "https" and bool(parts.hostname) and parts.username is None
                and parts.password is None and not parts.query and not parts.fragment
                and "@" not in parts.netloc)
    except ValueError:
        return False


def _provenance_gate(c):
    as_of = _time(c["as_of"])
    reasons = []
    pinned = set()
    for i, s in enumerate(c["sources"]):
        ok = True
        if not _REVISION.fullmatch(s["pinned_revision"]):
            reasons.append(f"source[{i}]:revision_not_pinned")
            ok = False
        if not _locator_stable(s["locator"]):
            reasons.append(f"source[{i}]:locator_not_stable")
            ok = False
        accessed = _time(s["accessed_at"])
        if accessed is None:
            reasons.append(f"source[{i}]:access_time_invalid")
            ok = False
        elif accessed > as_of:
            reasons.append(f"source[{i}]:access_after_as_of")
            ok = False
        if ok:
            pinned.add((s["source_id"], s["material_id"]))
    declared = {(s["source_id"], s["material_id"]) for s in c["sources"]}
    for j, f in enumerate(c["fields"]):
        if not f["sources"]:
            reasons.append(f"field[{j}]:no_source_provenance")
        for r in f["sources"]:
            key = (r["source_id"], r["material_id"])
            if key not in declared:
                reasons.append(f"field[{j}]:source_not_declared")
            elif key not in pinned:
                reasons.append(f"field[{j}]:source_not_pinned")
    return _from_reasons("provenance_pin", reasons)


def _rights_gate(c, rights_check):
    gate = "field_rights"
    if rights_check is None:
        return _gate(gate, "unknown", ["rights_check_unavailable"])
    reasons = []
    for op in OPERATIONS:
        requested = [f for f in c["fields"] if op in f["operations"]]
        if not requested:
            continue
        request = {
            "product_id": c["product_id"],
            "operation": op,
            "as_of": c["as_of"],
            "production": not c["synthetic"],
            "fields": [{"path": f["path"],
                        "sources": [dict(r) for r in f["sources"]]} for f in requested],
        }
        try:
            verdict = rights_check(request)
            allowed = getattr(verdict, "allowed", None)
            refs = getattr(verdict, "decision_refs", None)
        except Exception:  # an injected check failure is a denial, not a crash
            reasons.append(f"operation:{op}:rights_check_failed")
            continue
        if allowed is not True:
            reasons.append(f"operation:{op}:denied")
        elif type(refs) not in (tuple, list) or not refs:
            reasons.append(f"operation:{op}:permit_unreferenced")
        elif not c["synthetic"] and any(_is_synthetic_ref(ref) for ref in refs):
            reasons.append(f"operation:{op}:synthetic_permit_for_real_candidate")
    return _from_reasons(gate, reasons)


def _review_gate(c, review_check):
    gate = "review"
    if review_check is None:
        return _gate(gate, "unknown", ["review_check_unavailable"])
    try:
        result = review_check(c["candidate_id"], c["revision"])
    except Exception:
        return _gate(gate, "unmet", ["review_check_failed"])
    if type(result) is not tuple or len(result) != 2 or not all(type(v) is str for v in result):
        return _gate(gate, "unmet", ["review_result_invalid"])
    state, ref = result
    reasons = []
    if state != "accepted":
        reasons.append("review_not_accepted")
    if not ref:
        reasons.append("review_unreferenced")
    elif not c["synthetic"] and _is_synthetic_ref(ref):
        reasons.append("synthetic_review_for_real_candidate")
    return _from_reasons(gate, reasons)


def _consumer_gate(c, consumer_check):
    gate = "consumer_acceptance"
    if c["artifact_digest"] is None:
        return _gate(gate, "unmet", ["artifact_unidentified"])
    if consumer_check is None:
        return _gate(gate, "unknown", ["consumer_check_unavailable"])
    try:
        result = consumer_check(c["consumer"], c["candidate_id"], c["revision"], c["artifact_digest"])
    except Exception:
        return _gate(gate, "unmet", ["consumer_check_failed"])
    if (type(result) is not dict or set(result) != {"accepted", "artifact_digest", "receipt_ref"}
            or type(result["accepted"]) is not bool or type(result["artifact_digest"]) is not str
            or type(result["receipt_ref"]) is not str):
        return _gate(gate, "unmet", ["consumer_result_invalid"])
    reasons = []
    if result["accepted"] is not True:
        reasons.append("consumer_not_accepted")
    if result["artifact_digest"] != c["artifact_digest"]:
        reasons.append("receipt_digest_mismatch")
    if not result["receipt_ref"]:
        reasons.append("receipt_unreferenced")
    elif not c["synthetic"] and _is_synthetic_ref(result["receipt_ref"]):
        reasons.append("synthetic_receipt_for_real_candidate")
    return _from_reasons(gate, reasons)


def load_decision_register(path=DECISION_REGISTER_PATH):
    """Read the repository decision register. Status is never changed here."""
    from src.security.input_controls import parse_untrusted_json
    return parse_untrusted_json(Path(path).read_bytes())


def qualify(candidate, *, decision_register, rights_check=None, review_check=None,
            consumer_check=None, excluded_sources=frozenset()):
    """Return a QualificationReport. Missing checks are ``unknown``, never ``met``.

    ``rights_check(request)`` gets one request per operation in the shape of
    the draft source-use evaluator and must return an object with ``allowed``
    and ``decision_refs``. ``review_check(candidate_id, revision)`` returns
    ``(state, review_ref)``. ``consumer_check(consumer, candidate_id, revision,
    artifact_digest)`` returns ``{accepted, artifact_digest, receipt_ref}``.
    """
    try:
        c = _plain(candidate)
    except (TypeError, ValueError, RecursionError):
        c = None
    errors = ["candidate_not_plain_json"] if c is None else _shape_errors(c)
    if errors:
        gates = (_gate("shape", "unmet", errors),) + tuple(
            GateResult(g, "not_evaluated", (), RESPONSIBLE_ROLE[g], NEXT_ACTION[g])
            for g in GATES[1:])
        return QualificationReport(None, None, None, None, None, "not_qualified", gates, ())

    if isinstance(excluded_sources, (str, bytes)):
        raise TypeError("excluded_sources must not be a str or bytes")
    excluded = BUILT_IN_EXCLUDED_SOURCES | frozenset(
        s for s in excluded_sources if type(s) is str)
    gates = (
        _gate("shape", "met"),
        _selection_gate(c, decision_register),
        _slot_gate(c),
        _exclusion_gate(c, excluded),
        _provenance_gate(c),
        _rights_gate(c, rights_check),
        _review_gate(c, review_check),
        _consumer_gate(c, consumer_check),
    )
    if any(g.status != "met" for g in gates):
        outcome = "not_qualified"
    elif c["synthetic"]:
        outcome = "synthetic_rehearsal_gates_met"
    else:
        outcome = "all_gates_met"
    withheld = tuple(j for j, f in enumerate(c["fields"]) if f["withheld"])
    return QualificationReport(c["candidate_id"], c["revision"], c["slot"],
                               SLOTS[c["slot"]][0], c["synthetic"], outcome, gates, withheld)


def main(argv=None):
    """Check one candidate file against the repository register, offline.

    No rights, review or receiving check is wired here, so those gates report
    ``unknown``. Exit code 0 only when every gate is met.
    """
    from src.security.input_controls import UnsafeJSONError, parse_untrusted_json
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m src.pilots.qualification CANDIDATE.json", file=sys.stderr)
        return 2
    try:
        candidate = parse_untrusted_json(Path(args[0]).read_bytes())
    except (OSError, UnsafeJSONError):
        print("candidate file could not be read as bounded JSON", file=sys.stderr)
        return 2
    try:
        decision_register = load_decision_register()
    except (OSError, UnsafeJSONError):
        print("decision register could not be read as bounded JSON", file=sys.stderr)
        return 2
    report = qualify(candidate, decision_register=decision_register)
    print(json.dumps(report.as_document(), indent=2))
    return 0 if report.outcome in ("all_gates_met", "synthetic_rehearsal_gates_met") else 1


if __name__ == "__main__":
    raise SystemExit(main())
