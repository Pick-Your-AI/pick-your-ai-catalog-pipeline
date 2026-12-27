"""Offline tests for synthetic reversible entity resolution."""
from __future__ import annotations

from itertools import permutations
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from src.identity.resolution import Resolution, ResolutionError, propose  # noqa: E402

P = "urn:pya:synthetic:"
A, B, C = P + "model_family:a", P + "model_family:b", P + "model_family:c"


def dec(n, action, alias=None, surv=None, undoes=None):
    d = {"schema_version": "resolution-decision-draft-0.1.0", "synthetic": True,
         "decision_id": f"{P}resolution:{n}", "action": action,
         "reviewer_ref": P + "reviewer:one", "evidence_refs": [P + "evidence:one"]}
    if alias: d["alias_id"] = alias
    if surv: d["survivor_id"] = surv
    if undoes: d["undoes"] = f"{P}resolution:{undoes}"
    return d


class ProposeTests(unittest.TestCase):
    def test_exact_hash_and_scoped_id_before_label(self):
        recs = [{"id": P + "model_artifact:x", "kind": "model_artifact", "sha256": "a" * 64, "label": "m"},
                {"id": P + "model_artifact:y", "kind": "model_artifact", "sha256": "a" * 64, "label": "other"},
                {"id": A, "kind": "model_family", "label": "same"}, {"id": B, "kind": "model_family", "label": "same"}]
        got = propose(recs)
        self.assertEqual([g["confidence"] for g in got], ["exact", "low"])  # sorted by pair id
        self.assertTrue(all(g["needs_review"] and g["evidence"] and g["reasons"] for g in got))
        scoped = propose([{"id": A, "kind": "model_family", "external_ids": [{"scheme": "hub", "value": "1"}]},
                          {"id": B, "kind": "model_family", "external_ids": [{"scheme": "other", "value": "1"}]}])
        self.assertEqual(scoped, [])  # same value in a different scope is not a match

    def test_family_vs_release_fork_and_route_collisions(self):
        self.assertEqual(propose([{"id": A, "kind": "model_family", "label": "x"},
                                  {"id": P + "model_release:a", "kind": "model_release", "label": "x"}]), [])
        self.assertEqual(propose([{"id": A, "kind": "model_family", "label": "x", "forked_from": B},
                                  {"id": B, "kind": "model_family", "label": "x"}]), [])
        got = propose([{"id": A, "kind": "provider_offering", "label": "x", "route": "r1", "region": "e"},
                       {"id": B, "kind": "provider_offering", "label": "x", "route": "r2", "region": "e"}])
        self.assertEqual(got[0]["confidence"], "low")
        self.assertIn("provider_route_differs", got[0]["collisions"])

    def test_conflicting_artifact_digests_withhold_exact_confidence(self):
        got = propose([
            {
                "id": P + "model_artifact:x",
                "kind": "model_artifact",
                "sha256": "a" * 64,
                "external_ids": [{"scheme": "hub", "value": "same"}],
            },
            {
                "id": P + "model_artifact:y",
                "kind": "model_artifact",
                "sha256": "b" * 64,
                "external_ids": [{"scheme": "hub", "value": "same"}],
            },
        ])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["confidence"], "low")
        self.assertIn("artifact_hash_differs", got[0]["collisions"])

    def test_malformed_and_duplicate_records_rejected(self):
        for recs in ([{"id": "bad", "kind": "k"}], [{"id": A}], ["x"],
                     [{"id": A, "kind": "k"}, {"id": A, "kind": "k"}]):
            with self.assertRaises(ResolutionError):
                propose(recs)

    def test_malformed_external_ids_rejected_with_fixed_text(self):
        for ids in (None, "hub:1", {"scheme": "hub", "value": "1"}, [None], ["hub:1"], [{}],
                    [{"scheme": "hub"}], [{"kind": "doi", "value": "1"}],
                    [{"scheme": "hub", "value": ["1"]}], [{"scheme": "hub", "value": 1}],
                    [{"scheme": "hub", "value": None}], [{"scheme": "hub", "value": " "}],
                    [{"scheme": "", "value": "1"}]):
            with self.subTest(external_ids=ids):
                with self.assertRaises(ResolutionError) as cm:
                    propose([{"id": A, "kind": "model_family", "external_ids": ids},
                             {"id": B, "kind": "model_family", "external_ids": ids}])
                self.assertEqual(str(cm.exception), "malformed record")

    def test_blank_label_or_placeholder_hash_is_not_evidence(self):
        for fields in ({"label": ""}, {"label": "   "}, {"label": "\t\n"},
                       {"sha256": "unknown"}, {"sha256": " "}, {"sha256": "a" * 63}, {"sha256": "A" * 64},
                       {"sha256": "a" * 64 + "\n"}, {"sha256": 1}):
            with self.subTest(fields=fields):
                self.assertEqual(propose([{"id": A, "kind": "model_family", **fields},
                                          {"id": B, "kind": "model_family", **fields}]), [])

    def test_input_order_does_not_change_proposals(self):
        recs = [{"id": A, "kind": "model_family", "label": "x", "version": "1"},
                {"id": B, "kind": "model_family", "label": "x", "version": "2"},
                {"id": C, "kind": "model_family", "label": "x", "version": "1"}]
        expected = propose(recs)
        self.assertEqual([(g["left"], g["right"]) for g in expected], [(A, B), (A, C), (B, C)])
        for order in permutations(recs):
            self.assertEqual(propose(order), expected)


class ChainTests(unittest.TestCase):
    def setUp(self):
        self.r = Resolution([A, B, C])
        self.claims = {P + "claim:1": B, P + "claim:2": A}

    def test_merge_redirects_and_keeps_claims_reachable(self):
        self.r.record(dec(1, "merge", alias=B, surv=A))
        self.assertEqual(self.r.resolve(B), A)
        self.assertEqual(self.r.claims_for(A, self.claims), [P + "claim:1", P + "claim:2"])
        self.assertEqual(self.r.claims_for(B, self.claims), [])

    def test_old_pin_replays_prior_state(self):
        pin = len(self.r)
        self.r.record(dec(1, "merge", alias=B, surv=A))
        self.assertEqual(self.r.resolve(B, upto=pin), B)
        self.assertEqual(self.r.claims_for(B, self.claims, upto=pin), [P + "claim:1"])

    def test_split_and_undo_preserve_ids_and_history(self):
        self.r.record(dec(1, "merge", alias=B, surv=A))
        self.r.record(dec(2, "split", alias=B, surv=A))
        self.assertEqual(self.r.resolve(B), B)
        self.r.record(dec(3, "undo", undoes=2))  # undo the split: merged again
        self.assertEqual(self.r.resolve(B), A)
        self.r.record(dec(4, "undo", undoes=1))  # undo the original merge
        self.assertEqual(self.r.resolve(B), B)
        self.assertEqual(len(self.r), 4)
        self.assertEqual(self.r.resolve(B, upto=1), A)  # history still replays

    def test_failed_decisions_change_nothing(self):
        self.r.record(dec(1, "merge", alias=B, surv=A))
        before = len(self.r)
        bad = [dec(2, "merge", alias=A, surv=B),            # loop
               dec(3, "merge", alias=B, surv=C),            # alias already merged
               dec(4, "merge", alias=C, surv=C),            # identical
               dec(5, "merge", alias=C, surv=P + "x:unknown"),
               dec(6, "split", alias=C, surv=A),            # not merged
               dec(7, "undo", undoes=99),
               dec(1, "merge", alias=C, surv=A),            # duplicate decision id
               {**dec(8, "merge", alias=C, surv=A), "synthetic": False}]
        for d in bad:
            with self.assertRaises(ResolutionError):
                self.r.record(d)
        self.assertEqual(len(self.r), before)
        self.assertEqual(self.r.claims_for(A, self.claims), [P + "claim:1", P + "claim:2"])

    def test_double_undo_and_undo_of_undo_rejected(self):
        self.r.record(dec(1, "merge", alias=B, surv=A))
        self.r.record(dec(2, "undo", undoes=1))
        for d in (dec(3, "undo", undoes=1), dec(4, "undo", undoes=2)):
            with self.assertRaises(ResolutionError):
                self.r.record(d)

    def test_split_with_chained_alias_rejected(self):
        self.r.record(dec(1, "merge", alias=B, surv=A))
        self.r.record(dec(2, "merge", alias=C, surv=B))  # C -> B -> A
        with self.assertRaises(ResolutionError):
            self.r.record(dec(3, "split", alias=B, surv=A))  # would strand C on B
        self.assertEqual(len(self.r), 2)
        self.assertEqual(self.r.resolve(C), A)
        self.r.record(dec(4, "split", alias=C, surv=B))  # split the outer link first
        self.r.record(dec(5, "split", alias=B, surv=A))
        self.assertEqual((self.r.resolve(B), self.r.resolve(C)), (B, C))

    def test_undo_merge_with_chained_alias_rejected(self):
        self.r.record(dec(1, "merge", alias=B, surv=A))
        self.r.record(dec(2, "merge", alias=C, surv=B))
        with self.assertRaises(ResolutionError):
            self.r.record(dec(3, "undo", undoes=1))  # would strand C on B
        self.assertEqual(len(self.r), 2)
        self.assertEqual(self.r.resolve(C), A)
        self.r.record(dec(4, "undo", undoes=2))
        self.r.record(dec(5, "undo", undoes=1))
        self.assertEqual((self.r.resolve(B), self.r.resolve(C)), (B, C))

    def test_undo_split_cannot_loop_or_overwrite(self):
        self.r.record(dec(1, "merge", alias=B, surv=A))
        self.r.record(dec(2, "split", alias=B, surv=A))
        self.r.record(dec(3, "merge", alias=A, surv=B))
        with self.assertRaises(ResolutionError):
            self.r.record(dec(4, "undo", undoes=2))  # B -> A -> B loop
        r = Resolution([A, B, C])
        r.record(dec(1, "merge", alias=B, surv=A))
        r.record(dec(2, "split", alias=B, surv=A))
        r.record(dec(3, "merge", alias=B, surv=C))
        with self.assertRaises(ResolutionError):
            r.record(dec(4, "undo", undoes=2))  # would overwrite B -> C
        self.assertEqual((len(r), r.resolve(B)), (3, C))

    def test_pin_out_of_range_rejected(self):
        self.r.record(dec(1, "merge", alias=B, surv=A))
        self.assertEqual(self.r.resolve(B, upto=0), B)
        self.assertEqual(self.r.resolve(B, upto=1), A)
        for bad in (2, 5, -1, True, 1.0, "1"):
            with self.assertRaises(ResolutionError) as cm:
                self.r.resolve(B, upto=bad)
            self.assertEqual(str(cm.exception), "replay position out of range")
            with self.assertRaises(ResolutionError):
                self.r.claims_for(A, self.claims, upto=bad)

    def test_unknown_entity_and_bad_construction(self):
        with self.assertRaises(ResolutionError):
            self.r.resolve(P + "x:unknown")
        with self.assertRaises(ResolutionError):
            Resolution([])

    def test_stale_merge_undo_does_not_remove_newer_merge(self):
        self.r.record(dec(1, "merge", alias=B, surv=A))
        self.r.record(dec(2, "split", alias=B, surv=A))
        self.r.record(dec(3, "merge", alias=B, surv=A))
        with self.assertRaises(ResolutionError):
            self.r.record(dec(4, "undo", undoes=1))
        self.assertEqual(len(self.r), 3)
        self.assertEqual(self.r.resolve(B), A)
        self.assertEqual(self.r.resolve(B, upto=1), A)
        self.assertEqual(self.r.resolve(B, upto=2), B)
        self.assertEqual(self.r.claims_for(A, self.claims), [P + "claim:1", P + "claim:2"])

    def test_stale_split_undo_is_rejected_without_mutating_graph_or_pins(self):
        self.r.record(dec(1, "merge", alias=B, surv=A))
        self.r.record(dec(2, "split", alias=B, surv=A))
        self.r.record(dec(3, "merge", alias=B, surv=C))
        self.r.record(dec(4, "split", alias=B, surv=C))
        with self.assertRaises(ResolutionError):
            self.r.record(dec(5, "undo", undoes=2))
        self.assertEqual(len(self.r), 4)
        self.assertEqual(self.r.resolve(B), B)
        self.assertEqual(self.r.resolve(B, upto=1), A)
        self.assertEqual(self.r.resolve(B, upto=2), B)
        self.assertEqual(self.r.resolve(B, upto=3), C)
        self.assertEqual(self.r.claims_for(B, self.claims), [P + "claim:1"])
        self.assertEqual(self.r.claims_for(A, self.claims, upto=1), [P + "claim:1", P + "claim:2"])
        self.assertEqual(self.r.claims_for(C, self.claims, upto=3), [P + "claim:1"])

        # Also reject stale split undo after a subsequent merge was itself undone.
        r = Resolution([A, B, C])
        r.record(dec(1, "merge", alias=B, surv=A))
        r.record(dec(2, "split", alias=B, surv=A))
        r.record(dec(3, "merge", alias=B, surv=A))
        r.record(dec(4, "undo", undoes=3))
        with self.assertRaises(ResolutionError):
            r.record(dec(5, "undo", undoes=2))
        self.assertEqual((len(r), r.resolve(B), r.resolve(B, upto=3)), (4, B, A))

    def test_record_snapshots_evidence_refs(self):
        d = dec(1, "merge", alias=B, surv=A)
        ret = self.r.record(d)
        d["evidence_refs"].append(P + "evidence:caller")
        ret["evidence_refs"].append(P + "evidence:returned")
        self.assertEqual(self.r._chain[-1]["evidence_refs"], [P + "evidence:one"])

    def test_claims_for_validates_entity_and_pin_on_empty_claims(self):
        with self.assertRaises(ResolutionError):
            self.r.claims_for(P + "x:unknown", {})
        with self.assertRaises(ResolutionError):
            self.r.claims_for(A, {}, upto=1)
        self.assertEqual(self.r.claims_for(C, {}), [])


if __name__ == "__main__":
    unittest.main()
