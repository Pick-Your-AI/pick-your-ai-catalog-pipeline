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

    def test_ids_url_and_field_refuse_a_line_break(self):
        url = "https://example.invalid/org/repo"
        established = mutate(["research_repository", "status"], "established_and_accepted")
        established["research_repository"]["url"] = url
        self.assertEqual(errors(established), [])
        for end in ("\n", "\r\n", "\r"):
            bad_url = deepcopy(established)
            bad_url["research_repository"]["url"] = url + end
            for doc in (mutate(["packet_id"], PACKET["packet_id"] + end),
                        mutate(["schema_mapping", 0, "field"], "dataset.split_names" + end),
                        bad_url):
                self.assertNotEqual(errors(doc), [], repr(end))

    def test_unknown_measures_need_a_reason_and_are_not_zero(self):
        for blank in ("", "   ", "\t\n"):
            self.assertNotEqual(errors(mutate(["expected_volume"], {"value": None, "unknown_reason": blank})), [], repr(blank))
        self.assertNotEqual(errors(mutate(["expected_volume"], {"value": None, "unknown_reason": None})), [])
        self.assertNotEqual(errors(mutate(["expected_volume"], {"value": 5, "unknown_reason": "x"})), [])
        self.assertNotEqual(errors(mutate(["expected_volume"], {"value": "0", "unknown_reason": None})), [])
        self.assertEqual(errors(mutate(["expected_volume"], {"value": 0, "unknown_reason": None})), [])

    def test_an_allowed_use_needs_a_decision_reference(self):
        doc = mutate(["rights_assessment", "display"], "allowed_by_accepted_decision")
        self.assertNotEqual(errors(doc), [])
        for blank in ("", "   ", "\t\n"):
            bad = deepcopy(doc)
            bad["rights_assessment"]["rights_decision_ref"] = blank
            self.assertNotEqual(errors(bad), [], repr(blank))
        doc["rights_assessment"]["rights_decision_ref"] = "urn:pya:synthetic:rights:1"
        self.assertEqual(errors(doc), [])

    def test_passed_gate_needs_evidence_and_packet_never_admits(self):
        doc = mutate(["entry_gates", "eligible_sample", "status"], "passed")
        self.assertNotEqual(errors(doc), [])
        for blank in ("", "   ", "\t\n"):
            bad = deepcopy(doc)
            bad["entry_gates"]["eligible_sample"]["evidence_ref"] = blank
            self.assertNotEqual(errors(bad), [], repr(blank))
        doc["entry_gates"]["eligible_sample"]["evidence_ref"] = "urn:pya:synthetic:gate:1"
        self.assertEqual(errors(doc), [])
        self.assertNotEqual(errors(mutate(["admission_state"], "admitted")), [])
        self.assertNotEqual(errors(mutate(["coverage_claim"], "complete")), [])

    def test_accepted_owner_needs_a_named_assignee(self):
        doc = mutate(["maintenance_plan", "owner_status"], "accepted")
        self.assertNotEqual(errors(doc), [])
        for blank in ("", "   ", "\t\n"):
            bad = deepcopy(doc)
            bad["maintenance_plan"]["accepted_assignee"] = blank
            self.assertNotEqual(errors(bad), [], repr(blank))
        doc["maintenance_plan"]["accepted_assignee"] = "someone"
        self.assertEqual(errors(doc), [])
        self.assertNotEqual(errors(mutate(["maintenance_plan", "accepted_assignee"], "someone")), [])

    def test_mapping_scope_requires_non_whitespace(self):
        for blank in ("", "   ", "\t\n"):
            self.assertNotEqual(errors(mutate(["schema_mapping", 0, "scope"], blank)), [], repr(blank))

    def test_handoff_ref_allows_null_and_rejects_blank_strings(self):
        self.assertEqual(errors(mutate(["schema_mapping", 0, "handoff_ref"], None)), [])
        self.assertEqual(errors(mutate(["schema_mapping", 0, "handoff_ref"], "urn:pya:synthetic:handoff:1")), [])
        for blank in ("", "   ", "\t\n"):
            self.assertNotEqual(errors(mutate(["schema_mapping", 0, "handoff_ref"], blank)), [], repr(blank))

    def test_exclusions_reject_whitespace_items_and_duplicates(self):
        for bad in (["   "], ["\t\n"], ["Raw dataset rows", "   "], ["a", "a"]):
            self.assertNotEqual(errors(mutate(["exclusions"], bad)), [], repr(bad))

    def test_full_text_copy_and_empty_mapping_are_refused(self):
        self.assertNotEqual(errors(mutate(["schema_mapping", 0, "full_text_copy"], True)), [])
        self.assertNotEqual(errors(mutate(["schema_mapping"], [])), [])


if __name__ == "__main__":
    unittest.main()
