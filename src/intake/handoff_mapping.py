"""Exact-byte synthetic handoff rehearsal; never actual research or use authority.

Only a fixed repository-owned schema is read at import. Evaluation takes captured
bytes, never opens artifact paths, invokes callbacks, or adapts other protocols.

Contract: a structural problem in the handoff envelope raises fixed HandoffError
(bad argument types, proposal or decision bytes, artifact count or aggregate size,
unsafe or colliding artifact paths). A content problem in one declared artifact
whose bytes are present (empty, oversized, malformed, non-object or open shape)
does not raise; the receipt is quarantined with reason code invalid_artifact_bytes.
"""
from __future__ import annotations

from decimal import Decimal
import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from src.security.input_controls import UnsafeJSONError, parse_untrusted_json

MAX_BYTES = 65_536
MAX_TOTAL_BYTES = 262_144
MAX_ARTIFACTS = 16
MAX_DEPTH = 10
MAX_NODES = 4096
ROLES = ('source', 'owner', 'rights', 'receiver')
SCHEMA = json.loads((Path(__file__).resolve().parents[2] /
                     'schemas/research-handoff.schema.json').read_bytes())
_VALIDATORS = {name: Draft202012Validator(
    SCHEMA if name == 'proposal' else {'$defs': SCHEMA['$defs'], '$ref': '#/$defs/' + name})
    for name in ('proposal', 'artifact', 'registry')}
_DEVICES = {'con', 'prn', 'aux', 'nul', *(f'com{i}' for i in range(1, 10)),
            *(f'lpt{i}' for i in range(1, 10))}


class HandoffError(ValueError):
    """Fixed errors; no submitted text or parser-owned exception context."""


def _fail(code):
    raise HandoffError(code)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=True).encode('ascii')


def _load(raw, name):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES:
        _fail('invalid_payload_bytes')
    # Bound nesting before the recursive decoder; quoted braces do not count.
    depth = 0
    quoted = escaped = False
    for char in raw:
        if quoted:
            if escaped:
                escaped = False
            elif char == 92:
                escaped = True
            elif char == 34:
                quoted = False
        elif char == 34:
            quoted = True
        elif char in (91, 123):
            depth += 1
            if depth > MAX_DEPTH:
                _fail('invalid_bounded_json')
        elif char in (93, 125):
            depth -= 1
    value = None
    try:
        value = parse_untrusted_json(raw, max_bytes=MAX_BYTES,
                                     max_depth=MAX_DEPTH, max_nodes=MAX_NODES)
    except UnsafeJSONError:
        pass
    if value is None:
        _fail('invalid_bounded_json')
    pending, nodes = [value], 0
    while pending:
        item = pending.pop()
        nodes += 1
        if nodes > MAX_NODES or type(item) is Decimal:
            _fail('invalid_bounded_json')
        if type(item) is dict:
            pending.extend(item.keys())
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
    if not _VALIDATORS[name].is_valid(value):
        _fail('invalid_document_shape')
    return value


def _path(path):
    # The schema supplies the ASCII relative-path grammar. This check also
    # runs on caller dictionary keys before any schema or source lookup.
    if type(path) is not str or not 1 <= len(path) <= 160:
        _fail('unsafe_artifact_path')
    parts = path.split('/')
    for part in parts:
        if (not part or not part[0].isascii() or not part[0].isalnum()
                or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789_.-' for c in part)
                or part.endswith('.') or part.split('.')[0] in _DEVICES):
            _fail('unsafe_artifact_path')
    return path


def _paths(paths):
    seen = set()
    for path in paths:
        _path(path)
        if path in seen or any(path.startswith(p + '/') or p.startswith(path + '/')
                               for p in seen):
            _fail('ambiguous_artifact_path')
        seen.add(path)


def _capture(artifacts):
    if type(artifacts) is not dict or len(artifacts) > MAX_ARTIFACTS:
        _fail('invalid_artifact_dictionary')
    # Copy the exact built-in dict before reading its values or making decisions.
    captured = artifacts.copy()
    _paths(captured)
    total = 0
    for raw in captured.values():
        if type(raw) is not bytes:
            _fail('invalid_artifact_bytes')
        total += len(raw)
    if total > MAX_TOTAL_BYTES:
        _fail('artifact_budget_exceeded')
    return captured


def _decisions(proposal, registry, proposal_hash, reasons):
    entries = registry['decisions']
    ids = [item['id'] for item in entries]
    if len(ids) != len(set(ids)):
        reasons.add('ambiguous_fixture_decisions')
    references = [proposal['fixture_refs'][role]['id'] for role in ROLES]
    if len(set(references)) != len(ROLES):
        reasons.add('ambiguous_fixture_refs')
    predicates = {}
    for role in ROLES:
        reference = proposal['fixture_refs'][role]
        matches = [item for item in entries if item['id'] == reference['id']]
        valid = len(matches) == 1
        if valid:
            decision = matches[0]
            valid = (decision['revision'] == reference['revision']
                     and decision['role'] == role
                     and decision['state'] == 'fixture_approved'
                     and decision['proposal_sha256'] == proposal_hash)
            if role == 'rights':
                valid = valid and set(decision['permissions']) == {
                    'retrieval', proposal['intended_use']}
            else:
                valid = valid and not decision['permissions']
        predicates[role] = bool(valid)
        if not valid:
            reasons.add('missing_or_changed_' + role + '_fixture_pin')
    return predicates


def evaluate_handoff(proposal_bytes, artifacts, fixture_decisions_bytes):
    """Return deterministic JSON bytes with prepared-only or quarantine status.

    Every decision pins the entire exact proposal bytes, including raw artifact
    identities. Callers can fabricate matching fixture pins: no authentication or
    production gate is supplied here. Malformed envelope input raises fixed HandoffError;
    per-artifact content problems quarantine (see module docstring).
    No mutable caller container is retained; results and projections are bytes.
    """
    captured = _capture(artifacts)
    proposal = _load(proposal_bytes, 'proposal')
    registry = _load(fixture_decisions_bytes, 'registry')
    proposal_hash = _sha(proposal_bytes)
    reasons = set()
    predicates = _decisions(proposal, registry, proposal_hash, reasons)
    expected = proposal['artifacts']
    _paths(item['path'] for item in expected)
    if len({item['id'] for item in expected}) != len(expected):
        reasons.add('ambiguous_artifact_identity')
    if set(captured) != {item['path'] for item in expected}:
        reasons.add('missing_or_extra_artifact')
    fields = {}
    for entry in expected:
        raw = captured.get(entry['path'])
        if raw is None:
            continue
        try:
            artifact = _load(raw, 'artifact')
        except HandoffError:
            reasons.add('invalid_artifact_bytes')
            continue
        if _sha(raw) != entry['sha256'] or any(
                artifact[key] != entry[key] for key in ('id', 'revision', 'schema_version', 'kind')):
            reasons.add('changed_artifact_identity')
        if artifact['schema_version'] != 'synthetic-research-record-0.1' or artifact['revision'] != 1:
            reasons.add('unsupported_source_revision')
        if artifact['kind'] != 'synthetic_component':
            reasons.add('unsupported_source_kind')
        fields.update({(entry['path'], key): value for key, value in artifact['fields'].items()})
    target = proposal['target']
    if target['schema_version'] != 'synthetic-handoff-projection-0.1' or target['revision'] != 1:
        reasons.add('unsupported_target_revision')
    if target['kind'] != 'synthetic_component':
        reasons.add('unsupported_target_kind')
    used, outputs, projected = set(), set(), {}
    for mapping in proposal['mappings']:
        _path(mapping['source_path'])
        source = (mapping['source_path'], mapping['source_field'])
        if source in used or mapping['target_field'] in outputs:
            reasons.add('ambiguous_field_mapping')
        used.add(source)
        outputs.add(mapping['target_field'])
        if source not in fields:
            reasons.add('missing_source_field')
        elif mapping['transform'] == 'synthetic-copy-0.1':
            projected[mapping['target_field']] = fields[source]
        if mapping['transform'] != 'synthetic-copy-0.1':
            reasons.add('unsupported_transform')
    for omission in proposal['omissions']:
        _path(omission['source_path'])
        source = (omission['source_path'], omission['source_field'])
        if source in used:
            reasons.add('ambiguous_field_mapping')
        used.add(source)
        if source not in fields:
            reasons.add('missing_source_field')
    if set(fields) - used:
        reasons.add('unaccounted_source_field')
    result = {
        'schema_version': 'synthetic-research-handoff-receipt-0.1',
        'synthetic': True, 'evidence_level': 'local_synthetic_only',
        'status': 'quarantined' if reasons else 'fixture_prepared_only',
        'reasons': sorted(reasons), 'proposal_sha256': proposal_hash,
        'fixture_decisions_sha256': _sha(fixture_decisions_bytes),
        'observed_artifacts': [{'path': path, 'sha256': _sha(raw)}
                               for path, raw in sorted(captured.items())],
        'fixture_predicates': predicates,
        'actual_research_authority': False, 'actual_owner_acceptance': False,
        'rights_cleared': False, 'actual_receiving_acceptance': False,
        'publication_eligible': False, 'production_ready': False,
        'network_used': False,
    }
    if not reasons:
        result['projection'] = {'synthetic': True, **target, 'fields': projected}
    return _encode(result)
