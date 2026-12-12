"""Synthetic wire checks for the draft domain onboarding packet."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "schemas/domain-onboarding.schema.json").read_text())
PACKET = json.loads((Path(__file__).parent / "synthetic-packet.json").read_text())
MATRIX = json.loads((ROOT / "planning/coverage-matrix.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA)


def errors(doc):
    return list(VALIDATOR.iter_errors(doc))


def mutate(path, value):
    doc = deepcopy(PACKET)
    node = doc
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return doc


class DomainOnboardingTest(unittest.TestCase):
    def test_schema_is_valid_and_synthetic_packet_passes(self):
        Draft202012Validator.check_schema(SCHEMA)
        self.assertEqual(errors(PACKET), [])

    def test_domain_enum_matches_the_coverage_matrix(self):
        declared = {d["domain_id"] for d in MATRIX["domains"]}
        self.assertEqual(set(SCHEMA["properties"]["domain_id"]["enum"]), declared)

    def test_every_declared_domain_can_carry_a_packet(self):
        for domain in sorted(d["domain_id"] for d in MATRIX["domains"]):
            self.assertEqual(errors(mutate(["domain_id"], domain)), [], domain)

    def test_rejects_unlabeled_or_unknown_content(self):
        for doc in (mutate(["synthetic"], False), mutate(["domain_id"], "unlisted"),
                    mutate(["extra"], 1), mutate(["packet_id"], "urn:pya:real:x")):
            self.assertNotEqual(errors(doc), [])

    def test_proposed_repository_is_not_an_authority(self):
        self.assertNotEqual(errors(mutate(["research_repository", "treated_as_authority"], True)), [])
        doc = mutate(["research_repository", "status"], "unknown")
        doc["research_repository"]["treated_as_authority"] = True
        self.assertNotEqual(errors(doc), [])

    def test_established_repository_needs_a_url(self):
        doc = mutate(["research_repository", "status"], "established_and_accepted")
        self.assertNotEqual(errors(doc), [])
        doc["research_repository"]["url"] = "https://example.invalid/org/repo"
        self.assertEqual(errors(doc), [])

    def test_url_only_for_an_established_repository(self):
        url = "https://example.invalid/org/repo"
        for status in ("proposed_not_established", "unknown"):
            doc = mutate(["research_repository", "status"], status)
            doc["research_repository"]["url"] = url
            self.assertNotEqual(errors(doc), [], status)

    def test_whole_values_and_length_limits(self):
        doc = mutate(["research_repository", "status"], "established_and_accepted")
        repo = doc["research_repository"]
        repo["url"] = "https://example.invalid/org/repo"
        owner = doc["maintenance_plan"]
        owner.update(owner_status="accepted", accepted_assignee="Synthetic Reviewer")
        self.assertEqual(errors(doc), [])
        for obj, key, limit in ((doc, "packet_id", 256), (repo, "url", 512),
                                (doc["schema_mapping"][0], "field", 64),
                                (owner, "accepted_assignee", 64)):
            value = obj[key]
            boundary = value.ljust(limit, "a")
            obj[key] = boundary
            self.assertEqual(errors(doc), [], key)
            for invalid in ("", "   ", boundary + "a", " " + value, value + " ",
                            value + "\n", value + "\r\n", value + "\r",
                            value + "\u2028", value + "\u2029", value + "\tmore",
                            value + "\nmore", value + "\x00"):
                with self.subTest(key=key, invalid=invalid):
                    obj[key] = invalid
                    self.assertFalse(VALIDATOR.is_valid(doc))
            obj[key] = value

    def test_unknown_measures_need_a_reason_and_are_not_zero(self):
        self.assertNotEqual(errors(mutate(["expected_volume"], {"value": None, "unknown_reason": None})), [])
        self.assertNotEqual(errors(mutate(["expected_volume"], {"value": 5, "unknown_reason": "x"})), [])
        self.assertNotEqual(errors(mutate(["expected_volume"], {"value": "0", "unknown_reason": None})), [])
        self.assertEqual(errors(mutate(["expected_volume"], {"value": 0, "unknown_reason": None})), [])

    def test_an_allowed_use_needs_a_decision_reference(self):
        doc = mutate(["rights_assessment", "display"], "allowed_by_accepted_decision")
        self.assertNotEqual(errors(doc), [])
        doc["rights_assessment"]["rights_decision_ref"] = "urn:pya:synthetic:rights:1"
        self.assertEqual(errors(doc), [])

    def test_passed_gate_needs_evidence_and_packet_never_admits(self):
        doc = mutate(["entry_gates", "eligible_sample", "status"], "passed")
        self.assertNotEqual(errors(doc), [])
        self.assertNotEqual(errors(mutate(["admission_state"], "admitted")), [])
        self.assertNotEqual(errors(mutate(["coverage_claim"], "complete")), [])

    def test_accepted_owner_needs_a_named_assignee(self):
        doc = mutate(["maintenance_plan", "owner_status"], "accepted")
        self.assertNotEqual(errors(doc), [])
        self.assertNotEqual(errors(mutate(["maintenance_plan", "accepted_assignee"], "someone")), [])

    def test_full_text_copy_and_empty_mapping_are_refused(self):
        self.assertNotEqual(errors(mutate(["schema_mapping", 0, "full_text_copy"], True)), [])
        self.assertNotEqual(errors(mutate(["schema_mapping"], [])), [])


if __name__ == "__main__":
    unittest.main()
