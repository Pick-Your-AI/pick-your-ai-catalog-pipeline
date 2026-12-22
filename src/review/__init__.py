"""Offline, synthetic-only review queue with scoped decision states (CP-08.01).

A case holds one candidate revision, its field values and the digest of its
evidence packet. Reviewers record scoped decisions (evidence or rights) that
bind the exact candidate revision, the digest of the fields they cover and the
evidence packet digest. The case state is derived from the decisions that are
still valid for the current revision.

This module performs no I/O and no authentication. An actor kind or identity
is caller-supplied data, not verified authorization (CP-08.02, CP-13.01). Every
output is synthetic: an ``accepted`` state is never a publication, rights or
real review gate. Error messages are fixed text and never contain submitted
values.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import re

from src.quarantine import Attempt, QuarantineError, as_document as _gate_document

STATES = ("needs_input", "evidence_review", "rights_review", "needs_resolution",
          "accepted", "rejected")
SCOPES = ("evidence", "rights")
OUTCOMES = ("approve", "reject", "needs_input")
ACTOR_KINDS = ("human", "automation")
MAX_FIELDS = 256
MAX_DECISIONS = 512
MAX_RESOLVES = 16
MAX_DECISION_ID_LENGTH = 159  # claim ledger review receipt pattern limit
_SYNTHETIC = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]*\Z")
_PATH = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){0,7}\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class ReviewError(ValueError):
    """Fixed diagnostics only: never embed untrusted data."""


def _fail(message):
    raise ReviewError(message)


def _synthetic(value, *, max_length=256):
    return type(value) is str and len(value) <= max_length and _SYNTHETIC.fullmatch(value) is not None


@dataclass(frozen=True, slots=True)
class Actor:
    actor_id: str
    kind: str  # human or automation; caller-supplied, not authenticated


@dataclass(frozen=True, slots=True)
class Decision:
    decision_id: str
    reviewer: Actor
    scope: str
    outcome: str
    fields: tuple[str, ...]
    candidate_revision: int
    fields_sha256: str
    evidence_packet_sha256: str
    resolves: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Case:
    candidate_id: str
    author: Actor
    revision: int
    data: tuple[tuple[str, object], ...]
    evidence_packet_sha256: str
    gate_state: str
    decisions: tuple[Decision, ...]
    previous_data: tuple[tuple[str, object], ...] = ()
    invalidated_approval_ids: frozenset[str] = frozenset()


def _actor(actor):
    if type(actor) is not Actor:
        _fail("Expected an exact actor")
    if not _synthetic(actor.actor_id) or type(actor.kind) is not str or actor.kind not in ACTOR_KINDS:
        _fail("Actor must use a synthetic identity and a known kind")
    return actor


def _data(data):
    if type(data) is not dict or not 1 <= len(data) <= MAX_FIELDS:
        _fail("Candidate data must be a bounded, non-empty mapping")
    items = []
    for path, value in data.items():
        if type(path) is not str or len(path) > 128 or _PATH.fullmatch(path) is None:
            _fail("Invalid candidate field path")
        if value is not None and type(value) not in (str, int, bool):
            _fail("Candidate values must be exact strings, integers, booleans or null")
        if type(value) is str and len(value) > 4096:
            _fail("Candidate value is too long")
        items.append((path, value))
    return tuple(sorted(items))


def _packet(digest):
    if type(digest) is not str or _SHA256.fullmatch(digest) is None:
        _fail("Evidence packet digest must be lowercase SHA-256 hex")
    return digest


def _gate(attempt, candidate_id, revision):
    if type(attempt) is not Attempt:
        _fail("Expected an exact quarantine attempt")
    try:
        document = _gate_document(attempt)
    except QuarantineError:
        _fail("Invalid quarantine attempt")
    if document["candidate_id"] != candidate_id or document["revision"] != revision:
        _fail("Quarantine attempt is for another candidate revision")
    return document["state"]


def fields_digest(data, fields):
    """SHA-256 of the canonical JSON of the covered field values."""
    values = dict(data)
    covered = {path: values[path] for path in fields}
    encoded = json.dumps(covered, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def open_case(*, candidate_id, author, data, evidence_packet_sha256, gate_attempt):
    """Start a case at the revision of a supplied quarantine attempt."""
    if not _synthetic(candidate_id):
        _fail("Candidate identity must be synthetic")
    revision = gate_attempt.revision if type(gate_attempt) is Attempt else None
    gate_state = _gate(gate_attempt, candidate_id, revision)
    return Case(candidate_id, _actor(author), revision, _data(data),
                _packet(evidence_packet_sha256), gate_state, ())


def revise(case, *, data, evidence_packet_sha256, gate_attempt):
    """Return the case at a strictly newer revision; all decisions are kept."""
    _case(case)
    if type(gate_attempt) is not Attempt or type(gate_attempt.revision) is not int:
        _fail("Expected an exact quarantine attempt")
    if gate_attempt.revision <= case.revision:
        _fail("A revision must be strictly newer")
    gate_state = _gate(gate_attempt, case.candidate_id, gate_attempt.revision)
    revised = replace(case, revision=gate_attempt.revision, data=_data(data),
                      evidence_packet_sha256=_packet(evidence_packet_sha256),
                      gate_state=gate_state, previous_data=case.data)
    invalidated = case.invalidated_approval_ids.union(
        decision.decision_id for decision in case.decisions
        if decision.outcome == "approve" and not _valid(revised, decision)
    )
    return replace(revised, invalidated_approval_ids=invalidated)


def _case(case):
    if type(case) is not Case or type(case.decisions) is not tuple:
        _fail("Expected an exact case")


def _valid(case, decision):
    """A decision counts only while it still binds the current candidate."""
    if decision.decision_id in case.invalidated_approval_ids:
        return False
    if decision.evidence_packet_sha256 != case.evidence_packet_sha256:
        return False
    paths = {path for path, _ in case.data}
    if not set(decision.fields) <= paths:
        return False
    if decision.outcome != "approve" and decision.candidate_revision != case.revision:
        return False  # reject and needs_input lapse when a correction arrives
    return decision.fields_sha256 == fields_digest(case.data, decision.fields)


def _superseded_fields(decisions):
    covered = {}
    for resolver in decisions:
        for ref in resolver.resolves:
            covered.setdefault(ref, set()).update(resolver.fields)
    return covered


def _active_entries(case):
    # Supersession is permanent per resolved field: a decision stays excluded on
    # resolved fields even if the resolution later lapses, while retaining any
    # unaffected fields outside the resolution's field scope.
    superseded = _superseded_fields(case.decisions)
    entries = []
    for decision in case.decisions:
        remaining = tuple(p for p in decision.fields
                          if p not in superseded.get(decision.decision_id, ()))
        if remaining and _valid(case, decision):
            entries.append((decision, remaining))
    return entries


def _current(case):
    return [decision for decision, _ in _active_entries(case)]


def _conflicts(entries, scope):
    approvals = [(d, fs) for d, fs in entries if d.scope == scope and d.outcome == "approve"]
    rejects = [(d, fs) for d, fs in entries if d.scope == scope and d.outcome == "reject"]
    pairs = []
    for a, afs in approvals:
        for r, rfs in rejects:
            if set(afs) & set(rfs):
                pairs.append((a.decision_id, r.decision_id))
    return sorted(pairs)


def _scope_state(case, entries, scope):
    if _conflicts(entries, scope):
        return "needs_resolution"
    if any(d.scope == scope and d.outcome == "reject" for d, _ in entries):
        return "rejected"
    covered = {p for d, fs in entries if d.scope == scope and d.outcome == "approve" for p in fs}
    if covered != {path for path, _ in case.data}:
        return scope + "_review"
    return "approved"


def state(case):
    """Derive the case state from the decisions still valid for this revision."""
    _case(case)
    if case.gate_state != "needs_independent_review":
        return "needs_input"
    entries = _active_entries(case)
    if any(d.outcome == "needs_input" for d, _ in entries):
        return "needs_input"
    for scope in SCOPES:
        result = _scope_state(case, entries, scope)
        if result != "approved":
            return result
    return "accepted"


def decide(case, *, decision_id, reviewer, scope, outcome, fields,
           candidate_revision, evidence_packet_sha256, resolves=()):
    """Append one scoped decision bound to the exact current revision and packet."""
    _case(case)
    reviewer = _actor(reviewer)
    if len(case.decisions) >= MAX_DECISIONS:
        _fail("Too many decisions for one case")
    if (not _synthetic(decision_id, max_length=MAX_DECISION_ID_LENGTH)
            or any(d.decision_id == decision_id for d in case.decisions)):
        _fail("Decision identity must be synthetic, unique and at most 159 characters")
    if reviewer.kind != "human":
        _fail("Automation cannot record a review decision")
    if reviewer.actor_id == case.author.actor_id:
        _fail("The candidate author cannot review the candidate")
    if type(scope) is not str or scope not in SCOPES:
        _fail("Unknown review scope")
    if type(outcome) is not str or outcome not in OUTCOMES:
        _fail("Unknown review outcome")
    if type(candidate_revision) is not int or candidate_revision != case.revision:
        _fail("Decision is stale: the candidate revision changed")
    if _packet(evidence_packet_sha256) != case.evidence_packet_sha256:
        _fail("Decision is stale: the evidence packet changed")
    paths = {path for path, _ in case.data}
    if (type(fields) is not tuple or not fields or len(fields) > MAX_FIELDS
            or any(type(p) is not str for p in fields)
            or len(set(fields)) != len(fields) or not set(fields) <= paths):
        _fail("Decision fields must be a non-empty tuple of candidate paths")
    if case.gate_state != "needs_independent_review":
        _fail("A quarantined revision cannot be reviewed")
    if scope == "rights" and _scope_state(case, _active_entries(case), "evidence") != "approved":
        _fail("Rights review requires evidence approval of every field first")
    if type(resolves) is not tuple or len(resolves) > MAX_RESOLVES:
        _fail("Resolved decisions must be a bounded tuple")
    if resolves:
        entries = _active_entries(case)
        live = {d.decision_id: (d, fs) for d, fs in entries}
        if any(type(ref) is not str or ref not in live for ref in resolves):
            _fail("A resolution must name current decisions")
        named = set(resolves)
        if len(named) != len(resolves):
            _fail("A resolution must name each decision only once")
        pairs = [pair for pair in _conflicts(entries, scope)
                 if named & set(pair)]
        if not named <= {i for pair in pairs for i in pair}:
            _fail("A resolution may only resolve conflicting decisions in its scope")
        if any(not set(pair) <= named for pair in pairs):
            _fail("A resolution must name every decision of each conflict it touches")
        if reviewer.actor_id in {live[i][0].reviewer.actor_id for pair in pairs for i in pair}:
            _fail("A resolver must not be a party to the conflict")
        overlap = {p for a, r in pairs for p in set(live[a][1]) & set(live[r][1])}
        if not overlap <= set(fields):
            _fail("A resolution must cover every conflicted field")
    decision = Decision(decision_id, reviewer, scope, outcome, tuple(sorted(fields)),
                        case.revision, fields_digest(case.data, fields),
                        case.evidence_packet_sha256, tuple(sorted(resolves)))
    return replace(case, decisions=case.decisions + (decision,))


def decision_document(case, decision_id):
    """Machine-readable decision; never a real review or publication receipt."""
    _case(case)
    for decision in case.decisions:
        if decision.decision_id == decision_id:
            entries = dict((d.decision_id, fs) for d, fs in _active_entries(case))
            valid = decision.decision_id in entries
            active = tuple(entries.get(decision.decision_id, ()))
            covered = _superseded_fields(case.decisions).get(decision.decision_id, set())
            superseded = [p for p in decision.fields if p in covered]
            return {
                "schema_version": "0.1-draft",
                "synthetic": True,
                "satisfies_real_gate": False,
                "decision_id": decision.decision_id,
                "candidate_id": case.candidate_id,
                "candidate_revision": decision.candidate_revision,
                "evidence_packet_sha256": decision.evidence_packet_sha256,
                "fields": list(decision.fields),
                "fields_sha256": decision.fields_sha256,
                "scope": decision.scope,
                "outcome": decision.outcome,
                "reviewer": {"actor_id": decision.reviewer.actor_id,
                             "kind": decision.reviewer.kind},
                "resolves": list(decision.resolves),
                "valid_for_current_revision": valid,
                "active_fields": list(active),
                "active_fields_sha256": (fields_digest(case.data, active)
                                         if active else None),
                "superseded_fields": superseded,
            }
    _fail("Decision is not in the case")


def _receipt_id(case, document):
    payload = json.dumps(
        {
            "candidate_id": case.candidate_id,
            "candidate_revision": document["candidate_revision"],
            "decision_id": document["decision_id"],
            "evidence_packet_sha256": document["evidence_packet_sha256"],
            "fields": document["active_fields"],
            "fields_sha256": document["active_fields_sha256"],
            "scope": document["scope"],
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    digest = hashlib.sha256(payload.encode("ascii")).hexdigest()
    return f"urn:pya:synthetic:review-receipt:{digest}"


def ledger_review_trace(case, decision_id):
    """Review trace in the shape of the CP-06.01 synthetic claim ledger."""
    document = decision_document(case, decision_id)
    if not document["valid_for_current_revision"] or document["outcome"] != "approve":
        return {"state": "unreviewed"}  # stale or overruled by a resolution
    return {"state": "synthetic_review_receipt", "receipt_id": _receipt_id(case, document)}


def packet_view(case):
    """Review packet: exact field diff, packet digest, stale and conflicting decisions."""
    _case(case)
    before, after = dict(case.previous_data), dict(case.data)
    diff = []
    for path in sorted(set(before) | set(after)):
        if path not in before:
            change = "added"
        elif path not in after:
            change = "removed"
        elif (type(before[path]), before[path]) != (type(after[path]), after[path]):
            change = "changed"  # compare types too: True and 1 are different values
        else:
            continue
        diff.append({"path": path, "before": before.get(path), "after": after.get(path),
                     "change": change})
    superseded = _superseded_fields(case.decisions)
    entries = _active_entries(case)
    return {
        "synthetic": True,
        "satisfies_real_gate": False,
        "candidate_id": case.candidate_id,
        "revision": case.revision,
        "state": state(case),
        "gate_state": case.gate_state,
        "evidence_packet_sha256": case.evidence_packet_sha256,
        "diff": diff if case.previous_data else [],
        "current_decision_ids": sorted(d.decision_id for d, _ in entries),
        "stale_decision_ids": sorted(d.decision_id for d in case.decisions if not _valid(case, d)),
        "superseded_decision_ids": sorted(
            d.decision_id for d in case.decisions
            if set(d.fields) <= superseded.get(d.decision_id, set())
        ),
        "superseded_fields": {
            d.decision_id: [p for p in d.fields if p in superseded.get(d.decision_id, set())]
            for d in case.decisions if superseded.get(d.decision_id)
        },
        "conflicts": {scope: [list(pair) for pair in _conflicts(entries, scope)] for scope in SCOPES},
    }


def queue(cases):
    """Minimal maintainer queue: one plain row per case, ordered by state then identity."""
    if type(cases) is not tuple:
        _fail("Expected a tuple of cases")
    ids = set()
    rows = []
    for case in cases:
        _case(case)
        if case.candidate_id in ids:
            _fail("Duplicate candidate in queue")
        ids.add(case.candidate_id)
        view = packet_view(case)
        rows.append({"candidate_id": case.candidate_id, "revision": case.revision,
                     "state": view["state"],
                     "stale_decisions": len(view["stale_decision_ids"]),
                     "open_conflicts": sum(len(v) for v in view["conflicts"].values())})
    return sorted(rows, key=lambda r: (STATES.index(r["state"]), r["candidate_id"]))
