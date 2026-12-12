"""Synthetic runtime receipts: no real research, rights or receiver acceptance."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from src.intake.handoff_mapping import HandoffError, evaluate_handoff

ROOT = Path(__file__).resolve().parents[1]


def wire(value):
    return json.dumps(value, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class HandoffMappingTests(unittest.TestCase):
    def setUp(self):
        fixture = json.loads((ROOT / 'examples/synthetic/handoff.json').read_bytes())
        self.proposal = json.loads(fixture['proposal_json'])
        self.artifacts = {path: raw.encode() for path, raw in fixture['artifact_json'].items()}
        self.registry = json.loads(fixture['fixture_decisions_json'])
        self.path = next(iter(self.artifacts))
        self.repin()

    def repin(self):
        digest = sha(wire(self.proposal))
        for decision in self.registry['decisions']:
            decision['proposal_sha256'] = digest

    def change_artifact(self, change):
        artifact = json.loads(self.artifacts[self.path])
        change(artifact)
        raw = wire(artifact)
        self.artifacts[self.path] = raw
        entry = self.proposal['artifacts'][0]
        entry['sha256'] = sha(raw)
        for key in ('id', 'revision', 'schema_version', 'kind'):
            entry[key] = artifact[key]
        self.repin()

    def evaluate(self):
        return json.loads(evaluate_handoff(wire(self.proposal), self.artifacts, wire(self.registry)))

    def assert_quarantine(self, reason):
        receipt = self.evaluate()
        self.assertEqual(receipt['status'], 'quarantined')
        self.assertIn(reason, receipt['reasons'])
        self.assertNotIn('projection', receipt)
        return receipt

    def test_exact_fixture_and_no_actual_authority(self):
        receipt = self.evaluate()
        self.assertEqual(receipt['status'], 'fixture_prepared_only')
        self.assertEqual(receipt['projection']['fields'], {
            'name': 'Fictional component', 'price_decimal': '1.2300'})
        self.assertTrue(all(receipt['fixture_predicates'].values()))
        for key in ('actual_research_authority', 'actual_owner_acceptance',
                    'rights_cleared', 'actual_receiving_acceptance',
                    'publication_eligible', 'production_ready', 'network_used'):
            self.assertIs(receipt[key], False)

    def test_exact_proposal_whitespace_invalidates_all_pins(self):
        receipt = json.loads(evaluate_handoff(wire(self.proposal) + b' ',
                                             self.artifacts, wire(self.registry)))
        self.assertEqual(receipt['status'], 'quarantined')
        self.assertFalse(any(receipt['fixture_predicates'].values()))

    def test_changed_commit_map_revision_and_limitations_invalidate_pins(self):
        original = deepcopy(self.proposal)
        changes = [lambda p: p['producer'].update(commit='b' * 40),
                   lambda p: p['mappings'][0].update(target_field='renamed'),
                   lambda p: p.update(revision=2),
                   lambda p: p['limitations'].append('Another fixture limitation.'),
                   lambda p: p['omissions'][0].update(reason='unsupported_field'),
                   lambda p: p.update(intended_use='public_display')]
        for change in changes:
            with self.subTest(change=changes.index(change)):
                self.proposal = deepcopy(original)
                change(self.proposal)
                receipt = self.assert_quarantine('missing_or_changed_owner_fixture_pin')
                self.assertFalse(any(receipt['fixture_predicates'].values()))

    def test_changed_artifact_bytes_and_rebound_manifest_require_new_pins(self):
        self.artifacts[self.path] += b' '
        self.assert_quarantine('changed_artifact_identity')
        self.proposal['artifacts'][0]['sha256'] = sha(self.artifacts[self.path])
        self.assert_quarantine('missing_or_changed_source_fixture_pin')
        self.repin()
        self.assertEqual(self.evaluate()['status'], 'fixture_prepared_only')

    def test_multiple_artifacts_have_independent_field_coverage(self):
        artifact = {'synthetic': True, 'id': 'urn:pya:synthetic:second',
                    'revision': 1, 'schema_version': 'synthetic-research-record-0.1',
                    'kind': 'synthetic_component', 'fields': {'name': 'Second'}}
        raw = wire(artifact)
        path = 'research/second.json'
        self.artifacts[path] = raw
        self.proposal['artifacts'].append({'path': path, 'sha256': sha(raw),
            **{key: artifact[key] for key in ('id', 'revision', 'schema_version', 'kind')}})
        self.proposal['mappings'].append({'source_path': path, 'source_field': 'name',
            'target_field': 'second_name', 'transform': 'synthetic-copy-0.1'})
        self.repin()
        self.assertEqual(self.evaluate()['projection']['fields']['second_name'], 'Second')
        self.proposal['mappings'].pop()
        self.repin()
        self.assert_quarantine('unaccounted_source_field')

    def test_closed_artifact_shape_and_field_count_bound(self):
        for change in (lambda a: a.update(actual_authority=True),
                       lambda a: a['fields'].update(nested={'data': 'unsupported'}),
                       lambda a: a.update(fields={f'field_{i}': i for i in range(65)})):
            with self.subTest(change=str(change.__code__.co_firstlineno)):
                self.setUp()
                self.change_artifact(change)
                self.assert_quarantine('invalid_artifact_bytes')
        # A bad revision type is also copied into the proposal entry: envelope error.
        self.setUp()
        self.change_artifact(lambda a: a.update(revision=True))
        with self.assertRaises(HandoffError):
            self.evaluate()

    def test_fictional_source_identity_is_checked_against_bytes(self):
        self.proposal['artifacts'][0]['id'] = 'urn:pya:synthetic:wrong'
        self.repin()
        self.assert_quarantine('changed_artifact_identity')

    def test_unsupported_source_revisions_and_broad_kinds(self):
        for field, value, reason in (
            ('revision', 2, 'unsupported_source_revision'),
            ('schema_version', 'synthetic-research-record-9.0', 'unsupported_source_revision'),
            ('kind', 'dataset', 'unsupported_source_kind'),
            ('kind', 'paper', 'unsupported_source_kind'),
        ):
            with self.subTest(field=field, value=value):
                self.setUp()
                self.change_artifact(lambda a: a.update({field: value}))
                self.assert_quarantine(reason)

    def test_frozen_namespace_and_unknown_target_not_supported(self):
        for field, value, reason in (
            ('schema_version', 'builder-v1', 'unsupported_target_revision'),
            ('revision', 2, 'unsupported_target_revision'),
            ('kind', 'dataset', 'unsupported_target_kind'),
        ):
            with self.subTest(field=field):
                self.setUp()
                self.proposal['target'][field] = value
                self.repin()
                self.assert_quarantine(reason)

    def test_unsupported_transform(self):
        self.proposal['mappings'][0]['transform'] = 'synthetic-coerce-0.1'
        self.repin()
        self.assert_quarantine('unsupported_transform')

    def test_absent_artifact_and_fields_are_quarantined(self):
        raw = self.artifacts.pop(self.path)
        self.assert_quarantine('missing_or_extra_artifact')
        self.artifacts[self.path] = raw
        self.proposal['mappings'][0]['source_field'] = 'absent'
        self.repin()
        self.assert_quarantine('missing_source_field')

    def test_every_source_field_must_be_accounted_for(self):
        self.proposal['omissions'] = []
        self.repin()
        self.assert_quarantine('unaccounted_source_field')
        self.setUp()
        self.change_artifact(lambda a: a['fields'].update(extra='additional data'))
        self.assert_quarantine('unaccounted_source_field')

    def test_missing_omitted_field_is_not_a_valid_loss_record(self):
        self.proposal['omissions'][0]['source_field'] = 'absent'
        self.repin()
        self.assert_quarantine('missing_source_field')

    def test_duplicate_sources_targets_and_overlapping_omissions(self):
        for change in (
            lambda p: p['mappings'].append(deepcopy(p['mappings'][0])),
            lambda p: p['mappings'][1].update(target_field=p['mappings'][0]['target_field']),
            lambda p: p['omissions'].append({'source_path': self.path,
                'source_field': 'name', 'reason': 'unsupported_field'}),
            lambda p: p['omissions'].append(deepcopy(p['omissions'][0])),
        ):
            with self.subTest(change=str(change.__code__.co_firstlineno)):
                self.setUp()
                change(self.proposal)
                self.repin()
                self.assert_quarantine('ambiguous_field_mapping')

    def test_rights_and_receiving_pins_are_independent(self):
        for role in ('source', 'owner', 'rights', 'receiver'):
            with self.subTest(role=role):
                self.setUp()
                self.registry['decisions'] = [d for d in self.registry['decisions'] if d['role'] != role]
                receipt = self.assert_quarantine('missing_or_changed_' + role + '_fixture_pin')
                self.assertFalse(receipt['fixture_predicates'][role])
                self.assertTrue(all(value for key, value in receipt['fixture_predicates'].items() if key != role))

    def test_unknown_revoked_stale_or_wrong_role_decision(self):
        for field, value in (('state', 'unknown'), ('state', 'revoked'),
                             ('revision', 2), ('role', 'owner')):
            with self.subTest(field=field, value=value):
                self.setUp()
                self.registry['decisions'][0][field] = value
                self.assert_quarantine('missing_or_changed_source_fixture_pin')

    def test_rights_require_retrieval_and_exact_requested_use(self):
        for permissions in ([], ['internal_research'], ['retrieval'],
                            ['retrieval', 'public_display'],
                            ['retrieval', 'internal_research', 'redistribution']):
            with self.subTest(permissions=permissions):
                self.setUp()
                next(d for d in self.registry['decisions'] if d['role'] == 'rights')['permissions'] = permissions
                receipt = self.assert_quarantine('missing_or_changed_rights_fixture_pin')
                self.assertTrue(receipt['fixture_predicates']['receiver'])

    def test_duplicate_decision_identity_and_refs_are_quarantined(self):
        self.registry['decisions'].append(deepcopy(self.registry['decisions'][0]))
        self.assert_quarantine('ambiguous_fixture_decisions')
        self.setUp()
        self.proposal['fixture_refs']['owner'] = deepcopy(self.proposal['fixture_refs']['source'])
        self.repin()
        self.assert_quarantine('ambiguous_fixture_refs')

    def test_real_assertions_and_unknown_fields_are_malformed(self):
        for change in (lambda p: p.update(synthetic=False),
                       lambda p: p.update(publication_eligible=True),
                       lambda p: p['producer'].update(repository='https://real.example/research'),
                       lambda p: p['omissions'][0].update(reason='untrusted reason')):
            with self.subTest(change=str(change.__code__.co_firstlineno)):
                self.setUp()
                change(self.proposal)
                with self.assertRaises(HandoffError):
                    self.evaluate()

    def test_path_rejection_and_collision(self):
        for path in ('../data.json', '/data.json', 'a/../data.json', 'a\\b',
                     'https://user:password@example.invalid/data', 'a%2fb',
                     'nul.json', 'a./b', 'data.json\n'):
            with self.subTest(path=path):
                with self.assertRaises(HandoffError):
                    evaluate_handoff(wire(self.proposal), {path: b'{}'}, wire(self.registry))
        with self.assertRaises(HandoffError):
            evaluate_handoff(wire(self.proposal), {'a': b'{}', 'a/b': b'{}'}, wire(self.registry))

    def test_bounded_input_and_sanitized_errors(self):
        malformed = [b'{"secret-marker":', b'{"a":1,"a":2}', b'\xff',
                     b'{"a":NaN}', b'{"a":1.2}', b'{"a":1e0}',
                     b'[' * 11 + b']' * 11, b' ' * 65537,
                     wire({str(i): 0 for i in range(2100)}), b'{"a":"\\ud800"}']
        for raw in malformed:
            with self.subTest(size=len(raw)):
                with self.assertRaises(HandoffError) as caught:
                    evaluate_handoff(raw, self.artifacts, wire(self.registry))
                self.assertNotIn('secret-marker', str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
                self.assertIsNone(caught.exception.__cause__)

    def test_record_count_and_aggregate_byte_bounds(self):
        for artifacts in ({f'a{i}.json': b'{}' for i in range(17)},
                          {f'a{i}.json': b' ' * 65536 for i in range(5)}):
            with self.assertRaises(HandoffError):
                evaluate_handoff(wire(self.proposal), artifacts, wire(self.registry))

    def test_bad_declared_artifact_bytes_quarantine_instead_of_raising(self):
        for raw in (b'{"a":', b'[]', b'\xff', b'{}', b' ' * 65537, b'{"a":1,"a":2}'):
            with self.subTest(size=len(raw)):
                self.setUp()
                self.artifacts[self.path] = raw
                self.proposal['artifacts'][0]['sha256'] = sha(raw)
                self.repin()
                self.assert_quarantine('invalid_artifact_bytes')

    def test_mutable_payloads_and_user_defined_dicts_rejected(self):
        class HostileDict(dict):
            def copy(self):
                raise AssertionError('user callback invoked')
        for artifacts in (HostileDict(self.artifacts), {self.path: bytearray(b'{}')}):
            with self.assertRaises(HandoffError):
                evaluate_handoff(wire(self.proposal), artifacts, wire(self.registry))
        for raw in (bytearray(wire(self.proposal)), self.proposal, wire(self.proposal).decode()):
            with self.assertRaises(HandoffError):
                evaluate_handoff(raw, self.artifacts, wire(self.registry))

    def test_captured_artifacts_survive_caller_mutation(self):
        from src.intake import handoff_mapping
        original_load = handoff_mapping._load
        def mutate_after_capture(raw, name):
            self.artifacts.clear()
            return original_load(raw, name)
        with patch.object(handoff_mapping, '_load', side_effect=mutate_after_capture):
            receipt = self.evaluate()
        self.assertEqual(receipt['status'], 'fixture_prepared_only')
        self.assertFalse(self.artifacts)

    def test_deterministic_immutable_output_and_no_evaluation_io(self):
        proposal, registry = wire(self.proposal), wire(self.registry)
        first = evaluate_handoff(proposal, self.artifacts, registry)
        with patch('builtins.open', side_effect=AssertionError('unexpected I/O')):
            second = evaluate_handoff(proposal, dict(reversed(list(self.artifacts.items()))), registry)
        self.assertIs(type(first), bytes)
        self.assertEqual(first, second)
        self.assertEqual(first, wire(json.loads(first)))
        self.artifacts.clear()
        self.assertEqual(json.loads(first)['status'], 'fixture_prepared_only')


if __name__ == '__main__':
    unittest.main()
