"""Synthetic-only CP-08.01 review queue tests (no network, no real reviewers)."""
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator
from src.quarantine import GateFinding, append_attempt
from src.review import (Actor, ReviewError, decide, decision_document,
                        ledger_review_trace, open_case, packet_view, queue,
                        revise, state)

ROOT = Path(__file__).resolve().parents[2]
U = "urn:pya:synthetic:"
CANDIDATE = U + "candidate:one"
AUTHOR = Actor(U + "actor:author", "human")
R1 = Actor(U + "actor:reviewer-one", "human")
R2 = Actor(U + "actor:reviewer-two", "human")
R3 = Actor(U + "actor:reviewer-three", "human")
R4 = Actor(U + "actor:reviewer-four", "human")
BOT = Actor(U + "actor:enrichment-bot", "automation")
PACKET = "1" * 64
OTHER_PACKET = "2" * 64
DATA = {"spec.context_tokens": 8192, "spec.name": "Synthetic model", "spec.open_weights": True}
FIELDS = tuple(sorted(DATA))
GATES = ("schema", "identity", "evidence", "rights", "policy")


def attempt(revision, history=(), quarantined=False, candidate=CANDIDATE):
    findings = tuple(GateFinding(
        gate, "unknown" if quarantined and gate == "rights" else "pass",
        f"{U}eval:{candidate[-3:]}:{revision}:{gate}",
        "rights_unknown" if quarantined and gate == "rights" else None) for gate in GATES)
    return append_attempt(history, candidate_id=candidate, revision=revision, findings=findings)


def new_case(data=DATA, quarantined=False):
    history = attempt(1, quarantined=quarantined)
    return open_case(candidate_id=CANDIDATE, author=AUTHOR, data=dict(data),
                     evidence_packet_sha256=PACKET, gate_attempt=history[-1]), history


def add(case, n, reviewer=R1, scope="evidence", outcome="approve", fields=FIELDS,
        revision=None, packet=None, resolves=()):
    return decide(case, decision_id=f"{U}decision:{n}", reviewer=reviewer, scope=scope,
                  outcome=outcome, fields=fields,
                  candidate_revision=case.revision if revision is None else revision,
                  evidence_packet_sha256=case.evidence_packet_sha256 if packet is None else packet,
                  resolves=tuple(f"{U}decision:{r}" for r in resolves))


def revised(case, history, data, packet=PACKET, quarantined=False):
    history = attempt(case.revision + 1, history, quarantined=quarantined)
    return revise(case, data=dict(data), evidence_packet_sha256=packet,
                  gate_attempt=history[-1]), history


class StateTransitionTests(unittest.TestCase):
    def test_evidence_then_rights_then_accepted(self):
        case, _ = new_case()
        self.assertEqual(state(case), "evidence_review")
        case = add(case, 1)
        self.assertEqual(state(case), "rights_review")
        case = add(case, 2, reviewer=R2, scope="rights")
        self.assertEqual(state(case), "accepted")

    def test_partial_field_coverage_keeps_scope_open(self):
        case, _ = new_case()
        case = add(case, 1, fields=("spec.name",))
        self.assertEqual(state(case), "evidence_review")

    def test_rights_review_requires_evidence_approval_first(self):
        case, _ = new_case()
        with self.assertRaises(ReviewError):
            add(case, 1, scope="rights")

    def test_reject_and_needs_input_outcomes(self):
        case, _ = new_case()
        self.assertEqual(state(add(case, 1, outcome="reject")), "rejected")
        self.assertEqual(state(add(case, 1, outcome="needs_input")), "needs_input")

    def test_quarantined_revision_needs_input_and_cannot_be_reviewed(self):
        case, history = new_case(quarantined=True)
        self.assertEqual(state(case), "needs_input")
        with self.assertRaises(ReviewError):
            add(case, 1)
        case, _ = revised(case, history, DATA)
        self.assertEqual(state(case), "evidence_review")

    def test_reject_lapses_when_a_correction_arrives(self):
        case, history = new_case()
        case = add(case, 1, outcome="reject", fields=("spec.name",))
        case, _ = revised(case, history, DATA)
        self.assertEqual(state(case), "evidence_review")
        self.assertEqual(len(case.decisions), 1)  # history is kept


class ActorTests(unittest.TestCase):
    def test_author_cannot_review_own_candidate(self):
        case, _ = new_case()
        with self.assertRaises(ReviewError):
            add(case, 1, reviewer=AUTHOR)
        with self.assertRaises(ReviewError):
            add(case, 1, reviewer=Actor(AUTHOR.actor_id, "human"), scope="evidence")

    def test_automation_cannot_record_any_decision(self):
        case, _ = new_case()
        for outcome in ("approve", "reject", "needs_input"):
            with self.subTest(outcome=outcome), self.assertRaises(ReviewError):
                add(case, 1, reviewer=BOT, outcome=outcome)

    def test_forged_role_strings_and_identities_are_refused(self):
        case, _ = new_case()
        for actor in (Actor(U + "actor:x", "Human"), Actor(U + "actor:x", "maintainer"),
                      Actor("octocat", "human"), Actor(U + "Actor:X", "human")):
            with self.subTest(actor=actor), self.assertRaises(ReviewError):
                add(case, 1, reviewer=actor)

    def test_resolver_must_not_be_party_to_the_conflict(self):
        case, _ = new_case()
        case = add(add(case, 1), 2, reviewer=R2, outcome="reject", fields=("spec.name",))
        with self.assertRaises(ReviewError):
            add(case, 3, reviewer=R1, outcome="approve", fields=("spec.name",), resolves=(1, 2))


    def test_party_cannot_resolve_own_conflict_by_naming_the_other_side(self):
        case, _ = new_case()
        case = add(add(case, 1, fields=("spec.name",)), 2, reviewer=R2, outcome="reject",
                   fields=("spec.name",))
        self.assertEqual(state(case), "needs_resolution")
        for reviewer, refs in ((R1, (2,)), (R2, (1,)), (R1, (1, 2)), (R2, (1, 2))):
            with self.subTest(reviewer=reviewer.actor_id, refs=refs), \
                    self.assertRaises(ReviewError):
                add(case, 3, reviewer=reviewer, fields=("spec.name",), resolves=refs)
        self.assertEqual(state(case), "needs_resolution")

    def test_resolution_must_name_the_full_pair_and_cover_its_fields(self):
        case, _ = new_case()
        case = add(add(case, 1, fields=("spec.name",)), 2, reviewer=R2, outcome="reject",
                   fields=("spec.name",))
        for refs, fields in (((1,), ("spec.name",)), ((2,), ("spec.name",)),
                             ((1, 2), ("spec.context_tokens",))):
            with self.subTest(refs=refs, fields=fields), self.assertRaises(ReviewError):
                add(case, 3, reviewer=R3, fields=fields, resolves=refs)
        case = add(case, 3, reviewer=R3, fields=("spec.name",), resolves=(1, 2))
        self.assertEqual(packet_view(case)["conflicts"]["evidence"], [])

    def test_shared_reject_needs_an_independent_resolver_naming_every_pair(self):
        # A1 approve, R2 reject, A3 approve on one field: two pairs share the reject.
        name = ("spec.name",)
        case, _ = new_case()
        case = add(case, 1, reviewer=R1, fields=name)
        case = add(case, 2, reviewer=R2, outcome="reject", fields=name)
        case = add(case, 3, reviewer=R3, fields=name)
        self.assertEqual(packet_view(case)["conflicts"]["evidence"],
                         [[U + "decision:1", U + "decision:2"],
                          [U + "decision:3", U + "decision:2"]])
        # Naming only one pair touches the other pair through the shared reject.
        for refs in ((1, 2), (2, 3), (2,)):
            with self.subTest(refs=refs), self.assertRaises(ReviewError):
                add(case, 4, reviewer=R4, fields=name, resolves=refs)
        # A party to any pair cannot resolve, also when it names every pair.
        for reviewer in (R1, R2, R3):
            with self.subTest(reviewer=reviewer.actor_id), self.assertRaises(ReviewError):
                add(case, 4, reviewer=reviewer, fields=name, resolves=(1, 2, 3))
        self.assertEqual(state(case), "needs_resolution")
        # An independent resolver that names every pair resolves the case.
        resolved = add(case, 4, reviewer=R4, outcome="reject", fields=name, resolves=(1, 2, 3))
        self.assertEqual(packet_view(resolved)["conflicts"]["evidence"], [])
        self.assertEqual(packet_view(resolved)["current_decision_ids"], [U + "decision:4"])
        self.assertEqual(state(resolved), "rejected")


class BindingTests(unittest.TestCase):
    def test_decision_binds_revision_packet_and_field_digest(self):
        case, _ = new_case()
        case = add(case, 1)
        document = decision_document(case, U + "decision:1")
        self.assertEqual(document["candidate_id"], CANDIDATE)
        self.assertEqual(document["candidate_revision"], 1)
        self.assertEqual(document["evidence_packet_sha256"], PACKET)
        self.assertRegex(document["fields_sha256"], r"^[0-9a-f]{64}$")
        self.assertIs(document["satisfies_real_gate"], False)
        self.assertIs(document["synthetic"], True)

    def test_stale_revision_is_rejected(self):
        case, history = new_case()
        case, _ = revised(case, history, {**DATA, "spec.name": "Renamed"})
        with self.assertRaises(ReviewError):
            add(case, 1, revision=1)

    def test_stale_evidence_packet_is_rejected(self):
        case, _ = new_case()
        with self.assertRaises(ReviewError):
            add(case, 1, packet=OTHER_PACKET)

    def test_edit_invalidates_only_affected_approvals(self):
        case, history = new_case()
        case = add(case, 1, fields=("spec.context_tokens",))
        case = add(case, 2, reviewer=R2, fields=("spec.name", "spec.open_weights"))
        self.assertEqual(state(case), "rights_review")
        case, _ = revised(case, history, {**DATA, "spec.context_tokens": 4096})
        view = packet_view(case)
        self.assertEqual(view["state"], "evidence_review")
        self.assertEqual(view["stale_decision_ids"], [U + "decision:1"])
        self.assertEqual(view["current_decision_ids"], [U + "decision:2"])
        self.assertEqual(view["diff"], [{"path": "spec.context_tokens", "before": 8192,
                                         "after": 4096, "change": "changed"}])
        self.assertEqual(ledger_review_trace(case, U + "decision:1"), {"state": "unreviewed"})
        trace_two = ledger_review_trace(case, U + "decision:2")
        self.assertEqual(trace_two["state"], "synthetic_review_receipt")
        self.assertRegex(trace_two["receipt_id"], r"^urn:pya:synthetic:review-receipt:[0-9a-f]{64}$")

    def test_restoring_a_changed_field_requires_a_new_approval(self):
        case, history = new_case()
        case = add(case, 1, fields=("spec.context_tokens",))
        case = add(case, 2, reviewer=R2, fields=("spec.name", "spec.open_weights"))
        case, history = revised(case, history, {**DATA, "spec.context_tokens": 4096})
        case, _ = revised(case, history, DATA)
        self.assertEqual(state(case), "evidence_review")
        self.assertEqual(packet_view(case)["current_decision_ids"], [U + "decision:2"])
        self.assertEqual(packet_view(case)["stale_decision_ids"], [U + "decision:1"])
        self.assertFalse(decision_document(case, U + "decision:1")["valid_for_current_revision"])
        self.assertEqual(ledger_review_trace(case, U + "decision:1"), {"state": "unreviewed"})
        self.assertEqual(state(add(case, 3, fields=("spec.context_tokens",))), "rights_review")

    def test_type_only_change_invalidates_approval(self):
        case, history = new_case(data={"spec.flag": 1})
        case = add(case, 1, fields=("spec.flag",))
        case, _ = revised(case, history, {"spec.flag": True})
        self.assertEqual(state(case), "evidence_review")
        self.assertEqual(packet_view(case)["diff"][0]["change"], "changed")

    def test_new_evidence_packet_invalidates_every_approval(self):
        case, history = new_case()
        case = add(add(case, 1), 2, reviewer=R2, scope="rights")
        case, _ = revised(case, history, DATA, packet=OTHER_PACKET)
        self.assertEqual(state(case), "evidence_review")
        self.assertEqual(len(packet_view(case)["stale_decision_ids"]), 2)

    def test_restoring_a_prior_packet_requires_new_approvals(self):
        case, history = new_case()
        case = add(add(case, 1), 2, reviewer=R2, scope="rights")
        case, history = revised(case, history, DATA, packet=OTHER_PACKET)
        case, _ = revised(case, history, DATA)
        self.assertEqual(state(case), "evidence_review")
        self.assertEqual(packet_view(case)["current_decision_ids"], [])
        self.assertEqual(packet_view(case)["stale_decision_ids"],
                         [U + "decision:1", U + "decision:2"])

    def test_removed_field_invalidates_its_approval(self):
        case, history = new_case()
        case = add(case, 1)
        data = dict(DATA)
        del data["spec.open_weights"]
        case, _ = revised(case, history, data)
        self.assertEqual(state(case), "evidence_review")
        self.assertEqual(packet_view(case)["diff"][0]["change"], "removed")


class ConflictTests(unittest.TestCase):
    def test_conflicting_opinions_are_kept_until_explicit_resolution(self):
        case, _ = new_case()
        case = add(add(case, 1), 2, reviewer=R2, outcome="reject", fields=("spec.name",))
        view = packet_view(case)
        self.assertEqual(view["state"], "needs_resolution")
        self.assertEqual(view["conflicts"]["evidence"], [[U + "decision:1", U + "decision:2"]])
        case = add(case, 3, reviewer=R3, outcome="approve", resolves=(1, 2))
        self.assertEqual(state(case), "rights_review")
        self.assertEqual(len(case.decisions), 3)
        self.assertEqual(packet_view(case)["superseded_decision_ids"],
                         [U + "decision:1", U + "decision:2"])
        self.assertFalse(decision_document(case, U + "decision:2")["resolves"])

    def test_overruled_approval_stays_overruled_after_unrelated_edit(self):
        case, history = new_case()
        case = add(add(case, 10, fields=("spec.name",)), 11, reviewer=R2, outcome="reject",
                   fields=("spec.name",))
        case = add(case, 12, reviewer=R3, outcome="reject", fields=("spec.name",),
                   resolves=(10, 11))
        self.assertEqual(state(case), "rejected")
        case, _ = revised(case, history, {**DATA, "spec.context_tokens": 4096})
        view = packet_view(case)
        self.assertNotIn(U + "decision:10", view["current_decision_ids"])
        self.assertEqual(view["superseded_decision_ids"], [U + "decision:10", U + "decision:11"])
        self.assertEqual(view["stale_decision_ids"], [U + "decision:11", U + "decision:12"])
        self.assertEqual(view["conflicts"]["evidence"], [])
        self.assertEqual(view["state"], "evidence_review")
        self.assertFalse(decision_document(case, U + "decision:10")["valid_for_current_revision"])
        self.assertEqual(ledger_review_trace(case, U + "decision:10"), {"state": "unreviewed"})

    def test_resolution_preserves_decisions_on_untouched_fields(self):
        case, _ = new_case()
        case = add(case, 1, reviewer=R1, fields=("spec.context_tokens",))
        case = add(case, 2, reviewer=R1, fields=("spec.name", "spec.open_weights"))
        case = add(case, 3, reviewer=R2, outcome="reject", fields=("spec.name",))
        self.assertEqual(state(case), "needs_resolution")
        resolved = add(case, 4, reviewer=R3, outcome="approve",
                       fields=("spec.name", "spec.open_weights"), resolves=(2, 3))
        view = packet_view(resolved)
        self.assertEqual(state(resolved), "rights_review")
        self.assertEqual(view["current_decision_ids"], [U + "decision:1", U + "decision:4"])
        self.assertEqual(view["superseded_decision_ids"], [U + "decision:2", U + "decision:3"])
        self.assertEqual(view["stale_decision_ids"], [])
        self.assertTrue(decision_document(resolved, U + "decision:1")["valid_for_current_revision"])
        trace_one = ledger_review_trace(resolved, U + "decision:1")
        self.assertEqual(trace_one["state"], "synthetic_review_receipt")
        self.assertRegex(trace_one["receipt_id"], r"^urn:pya:synthetic:review-receipt:[0-9a-f]{64}$")

    def test_partial_resolution_preserves_unaffected_fields_in_multi_field_decision(self):
        case, _ = new_case()
        case = add(case, 1, reviewer=R1, fields=("spec.context_tokens",))
        case = add(case, 2, reviewer=R1, fields=("spec.name", "spec.open_weights"))
        case = add(case, 3, reviewer=R2, outcome="reject", fields=("spec.name",))
        self.assertEqual(state(case), "needs_resolution")
        resolved = add(case, 4, reviewer=R3, outcome="approve",
                       fields=("spec.name",), resolves=(2, 3))
        view = packet_view(resolved)
        # decision:2 remains current on unaffected field spec.open_weights.
        self.assertEqual(state(resolved), "rights_review")
        self.assertEqual(view["current_decision_ids"],
                         [U + "decision:1", U + "decision:2", U + "decision:4"])
        self.assertEqual(view["superseded_decision_ids"], [U + "decision:3"])
        self.assertEqual(view["conflicts"]["evidence"], [])
        self.assertTrue(decision_document(resolved, U + "decision:2")["valid_for_current_revision"])
        self.assertEqual(ledger_review_trace(resolved, U + "decision:2")["state"],
                         "synthetic_review_receipt")
        # An unaffected rejection on a multi-field decision also stays active.
        rej_case, _ = new_case()
        rej_case = add(rej_case, 1, reviewer=R1, outcome="reject",
                       fields=("spec.name", "spec.open_weights"))
        rej_case = add(rej_case, 2, reviewer=R2, outcome="approve", fields=("spec.name",))
        rej_resolved = add(rej_case, 3, reviewer=R3, outcome="approve",
                           fields=("spec.name",), resolves=(1, 2))
        self.assertEqual(state(rej_resolved), "rejected")

    def test_editing_superseded_field_invalidates_surviving_approval(self):
        case, _ = new_case()
        case = add(case, 2, reviewer=R1, fields=("spec.name", "spec.open_weights"))
        case = add(case, 3, reviewer=R2, outcome="reject", fields=("spec.name",))
        resolved = add(case, 4, reviewer=R3, outcome="approve",
                       fields=("spec.name",), resolves=(2, 3))
        updated_data = dict(DATA)
        updated_data["spec.name"] = "ExampleModelRenamed"
        revised = revise(resolved, data=updated_data,
                         evidence_packet_sha256=PACKET, gate_attempt=attempt(2)[-1])
        view = packet_view(revised)
        self.assertIn(U + "decision:2", view["stale_decision_ids"])
        self.assertFalse(decision_document(revised, U + "decision:2")["valid_for_current_revision"])
        self.assertEqual(ledger_review_trace(revised, U + "decision:2"), {"state": "unreviewed"})
        self.assertEqual(state(revised), "evidence_review")

    def test_reject_resolution_narrows_overruled_decision_to_remaining_fields(self):
        case, _ = new_case()
        case = add(case, 2, reviewer=R1, fields=("spec.name", "spec.open_weights"))
        case = add(case, 3, reviewer=R2, outcome="reject", fields=("spec.name",))
        resolved = add(case, 4, reviewer=R3, outcome="reject",
                       fields=("spec.name",), resolves=(2, 3))
        self.assertEqual(state(resolved), "rejected")
        doc = decision_document(resolved, U + "decision:2")
        self.assertTrue(doc["valid_for_current_revision"])
        self.assertEqual(doc["active_fields"], ["spec.open_weights"])
        self.assertEqual(doc["superseded_fields"], ["spec.name"])
        schema = json.loads((ROOT / "schemas/review-decision.schema.json").read_text())
        self.assertEqual(list(Draft202012Validator(schema).iter_errors(doc)), [])
        # The receipt binds to the remaining field only.
        narrow = add(new_case()[0], 2, reviewer=R1, fields=("spec.open_weights",))
        self.assertEqual(decision_document(narrow, U + "decision:2")["active_fields_sha256"],
                         doc["active_fields_sha256"])
        self.assertNotEqual(doc["active_fields_sha256"], doc["fields_sha256"])
        self.assertEqual(ledger_review_trace(resolved, U + "decision:2")["state"],
                         "synthetic_review_receipt")
        view = packet_view(resolved)
        self.assertEqual(view["superseded_fields"],
                         {U + "decision:2": ["spec.name"], U + "decision:3": ["spec.name"]})
        self.assertEqual(view["superseded_decision_ids"], [U + "decision:3"])

    def test_decision_receipts_bind_to_distinct_case_identity(self):
        case_one, _ = new_case()
        other_id = U + "candidate:two"
        other_attempt = attempt(1, candidate=other_id)[-1]
        case_two = open_case(candidate_id=other_id, author=AUTHOR, data=dict(DATA),
                             evidence_packet_sha256=PACKET, gate_attempt=other_attempt)
        same_decision_id = U + "decision:1"
        case_one = add(case_one, 1, fields=("spec.name",))
        case_two = decide(case_two, decision_id=same_decision_id, reviewer=R1,
                          scope="evidence", outcome="approve", fields=("spec.name",),
                          candidate_revision=1, evidence_packet_sha256=PACKET)
        doc_one = decision_document(case_one, same_decision_id)
        doc_two = decision_document(case_two, same_decision_id)
        self.assertEqual(doc_one["candidate_id"], CANDIDATE)
        self.assertEqual(doc_two["candidate_id"], other_id)
        self.assertNotEqual(doc_one["candidate_id"], doc_two["candidate_id"])
        trace_one = ledger_review_trace(case_one, same_decision_id)
        trace_two = ledger_review_trace(case_two, same_decision_id)
        self.assertEqual(trace_one["state"], "synthetic_review_receipt")
        self.assertEqual(trace_two["state"], "synthetic_review_receipt")
        self.assertNotEqual(trace_one["receipt_id"], trace_two["receipt_id"])
        self.assertEqual(trace_one, ledger_review_trace(case_one, same_decision_id))
        schema = json.loads((ROOT / "schemas/review-decision.schema.json").read_text())
        validator = Draft202012Validator(schema)
        self.assertEqual(list(validator.iter_errors(doc_one)), [])
        self.assertEqual(list(validator.iter_errors(doc_two)), [])
        with self.assertRaises(ReviewError):
            decision_document(case_two, U + "decision:other")

    def test_resolution_must_name_conflicting_current_decisions(self):
        case, _ = new_case()
        case = add(case, 1)
        with self.assertRaises(ReviewError):
            add(case, 2, reviewer=R2, resolves=(1,))
        with self.assertRaises(ReviewError):
            add(case, 2, reviewer=R2, resolves=(9,))

    def test_resolution_cannot_repeat_a_decision_identity(self):
        case, _ = new_case()
        case = add(add(case, 1), 2, reviewer=R2, outcome="reject", fields=("spec.name",))
        with self.assertRaises(ReviewError):
            add(case, 3, reviewer=R3, resolves=(1, 2, 2))
        self.assertEqual(state(case), "needs_resolution")

    def test_duplicate_decision_identity_is_rejected(self):
        case, _ = new_case()
        case = add(case, 1, fields=("spec.name",))
        with self.assertRaises(ReviewError):
            add(case, 1, reviewer=R2, fields=("spec.name",))


class InputTests(unittest.TestCase):
    def test_gate_attempt_must_match_candidate(self):
        other = attempt(1, candidate=U + "candidate:two")
        with self.assertRaises(ReviewError):
            open_case(candidate_id=CANDIDATE, author=AUTHOR, data=dict(DATA),
                      evidence_packet_sha256=PACKET, gate_attempt=other[-1])

    def test_revision_must_increase(self):
        case, history = new_case()
        with self.assertRaises(ReviewError):
            revise(case, data=dict(DATA), evidence_packet_sha256=PACKET,
                   gate_attempt=history[-1])

    def test_bad_values_and_fields_fail_with_fixed_messages(self):
        secret = "do-not-echo-this-value"
        for data in ({"Spec.X": 1}, {"spec.x": 1.5}, {"spec.x": [secret]}, {}, {secret: 1}):
            with self.subTest(data=data), self.assertRaises(ReviewError) as caught:
                new_case(data=data)
            self.assertNotIn(secret, str(caught.exception))
        case, _ = new_case()
        for fields in ((), ("spec.missing",), ["spec.name"], ("spec.name", "spec.name")):
            with self.subTest(fields=fields), self.assertRaises(ReviewError):
                add(case, 1, fields=fields)

    def test_unknown_scope_or_outcome(self):
        case, _ = new_case()
        with self.assertRaises(ReviewError):
            add(case, 1, scope="editorial")
        with self.assertRaises(ReviewError):
            add(case, 1, outcome="approved")


class QueueAndSchemaTests(unittest.TestCase):
    def test_queue_rows_are_ordered_and_unique(self):
        case, _ = new_case()
        rows = queue((add(case, 1),))
        self.assertEqual(rows, [{"candidate_id": CANDIDATE, "revision": 1,
                                 "state": "rights_review", "stale_decisions": 0,
                                 "open_conflicts": 0}])
        with self.assertRaises(ReviewError):
            queue((case, case))

    def test_documents_match_the_draft_schema(self):
        schema = json.loads((ROOT / "schemas/review-decision.schema.json").read_text())
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        case, history = new_case()
        case = add(add(case, 1), 2, reviewer=R2, outcome="reject", fields=("spec.name",))
        case = add(case, 3, reviewer=R3, fields=("spec.name",), resolves=(1, 2))
        case, _ = revised(case, history, {**DATA, "spec.name": "Changed"})
        for n in (1, 2, 3):
            document = decision_document(case, f"{U}decision:{n}")
            self.assertEqual(list(validator.iter_errors(document)), [])
        document["reviewer"]["kind"] = "automation"
        self.assertTrue(list(validator.iter_errors(document)))
        document["reviewer"]["kind"] = "human"
        document["satisfies_real_gate"] = True
        self.assertTrue(list(validator.iter_errors(document)))

    def test_decision_identity_fits_the_claim_ledger_receipt(self):
        schema = json.loads((ROOT / "schemas/review-decision.schema.json").read_text())
        validator = Draft202012Validator(schema)
        case, _ = new_case()
        prefix = U + "decision:"
        decision_id = prefix + "a" * (159 - len(prefix))
        case = add(case, decision_id.removeprefix(prefix))
        document = decision_document(case, decision_id)
        self.assertTrue(validator.is_valid(document))
        trace = ledger_review_trace(case, decision_id)
        self.assertEqual(trace["state"], "synthetic_review_receipt")
        self.assertRegex(trace["receipt_id"], r"^urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,140}$")
        self.assertLessEqual(len(trace["receipt_id"]), 159)
        with self.assertRaises(ReviewError):
            add(case, decision_id.removeprefix(prefix) + "a")
        self.assertFalse(validator.is_valid({**document, "decision_id": decision_id + "a"}))
        self.assertFalse(validator.is_valid({**document, "resolves": [decision_id + "a"]}))

    @unittest.skipUnless((ROOT / "schemas/claim.schema.json").is_file(),
                         "requires the merged claim ledger schema")
    def test_ledger_trace_matches_merged_claim_schema(self):
        schema = json.loads((ROOT / "schemas/claim.schema.json").read_text())
        validator = Draft202012Validator({**schema["properties"]["review"], "$defs": schema["$defs"]})
        case, _ = new_case()
        prefix = U + "decision:"
        suffix = "a" * (159 - len(prefix))
        decision_id = prefix + suffix
        case = add(case, suffix)
        trace = ledger_review_trace(case, decision_id)
        self.assertTrue(validator.is_valid(trace))
        self.assertFalse(validator.is_valid({**trace, "receipt_id": U + "a" * 142}))


    def test_schema_patterns_refuse_a_trailing_newline(self):
        schema = json.loads((ROOT / "schemas/review-decision.schema.json").read_text())
        validator = Draft202012Validator(schema)
        case, _ = new_case()
        case = add(case, 1, fields=("spec.name",))
        good = decision_document(case, U + "decision:1")
        self.assertEqual(list(validator.iter_errors(good)), [])
        for key, value in (("fields", ["spec.name\n"]), ("fields_sha256", good["fields_sha256"] + "\n"),
                           ("evidence_packet_sha256", PACKET + "\n"),
                           ("decision_id", good["decision_id"] + "\n")):
            with self.subTest(key=key):
                self.assertTrue(list(validator.iter_errors({**good, key: value})))

if __name__ == "__main__":
    unittest.main()
