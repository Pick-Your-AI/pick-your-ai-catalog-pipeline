"""Draft handling classes for quarantine causes; synthetic, no release meaning."""
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator

from src.quarantine import (GATES, HANDLING, CAUSES, append_attempt, as_document,
                            evaluate_batch, handling)
from tests.test_quarantine import CANDIDATE, CASES, checks

SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "schemas/disposition.schema.json").read_text())


class HandlingTests(unittest.TestCase):
    def one(self, failed, revision=1, history=()):
        return append_attempt(history, candidate_id=CANDIDATE, revision=revision,
                              findings=checks(revision, failed))

    def test_every_cause_has_a_class(self):
        self.assertEqual(set(HANDLING), set(CAUSES))

    def test_class_per_cause(self):
        expected = {"schema": "retryable", "evidence": "retryable",
                    "identity": "reviewable", "rights": "reviewable",
                    "policy": "excluded_until_policy_change"}
        for gate, klass in expected.items():
            with self.subTest(gate):
                self.assertEqual(handling(self.one((gate,))[-1]), klass)

    def test_most_restrictive_class_wins(self):
        self.assertEqual(handling(self.one(("schema", "rights"))[-1]), "reviewable")
        self.assertEqual(handling(self.one(("schema", "rights", "policy"))[-1]),
                         "excluded_until_policy_change")

    def test_all_pass_is_reviewable_not_released(self):
        item = self.one(())[-1]
        self.assertEqual(handling(item), "reviewable")
        self.assertNotIn("release", json.dumps(as_document(item)))

    def test_document_has_handling_and_matches_schema(self):
        for failed in ((), ("schema",), GATES):
            document = as_document(self.one(failed)[-1])
            self.assertEqual(list(Draft202012Validator(SCHEMA).iter_errors(document)), [])
        bad = dict(as_document(self.one(("schema",))[-1]), handling="released")
        self.assertTrue(list(Draft202012Validator(SCHEMA).iter_errors(bad)))
        for failed in ((), ("rights",), ("policy",)):
            for wrong in ("retryable", "reviewable", "excluded_until_policy_change"):
                doc = as_document(self.one(failed)[-1])
                if wrong != doc["handling"]:
                    self.assertTrue(list(Draft202012Validator(SCHEMA).iter_errors({**doc, "handling": wrong})))

    def test_retry_keeps_prior_class_and_fully_reevaluates(self):
        first = self.one(("policy",))
        second = self.one(("schema",), revision=2, history=first)
        self.assertEqual(handling(second[0]), "excluded_until_policy_change")
        self.assertEqual(handling(second[1]), "retryable")
        self.assertEqual(len(second), 2)

    def test_prior_policy_exclusion_is_preserved_in_history_across_reentries(self):
        first = self.one(("policy",))
        still_denied = self.one(("schema", "policy"), revision=2, history=first)
        later_schema_only = self.one(("schema",), revision=2, history=first)
        later_all_pass = self.one((), revision=3, history=later_schema_only)

        # Single-attempt serialization describes that attempt's proposed class only.
        self.assertEqual(as_document(still_denied[1])["handling"], "excluded_until_policy_change")
        self.assertEqual(as_document(later_schema_only[1])["handling"], "retryable")
        self.assertEqual(as_document(later_all_pass[2])["handling"], "reviewable")
        self.assertEqual(as_document(later_all_pass[2])["state"], "needs_independent_review")

        # Retained history preserves the earlier policy exclusion without overwriting it.
        self.assertIs(later_schema_only[0], first[0])
        self.assertIs(later_all_pass[0], first[0])
        self.assertEqual(as_document(later_all_pass[0])["handling"], "excluded_until_policy_change")
        self.assertEqual(as_document(later_all_pass[0])["causes"], ["policy_denied"])
        self.assertTrue(any("policy_denied" in entry.causes for entry in later_all_pass[:-1]))

    def test_mixed_batch_classes_are_independent(self):
        items = (
            ("urn:pya:synthetic:candidate:a", 1, (), checks(1, ("policy",))),
            ("urn:pya:synthetic:candidate:b", 1, (), checks(1, ("schema",))),
            "malformed",
        )
        out = evaluate_batch(items)
        self.assertEqual(handling(out[0][1][-1]), "excluded_until_policy_change")
        self.assertEqual(handling(out[1][1][-1]), "retryable")
        self.assertEqual(out[2][2], "malformed_batch_item")


if __name__ == "__main__":
    unittest.main()
