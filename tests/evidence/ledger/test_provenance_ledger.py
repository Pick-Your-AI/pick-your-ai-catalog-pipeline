"""Synthetic-only CP-06.01 provenance ledger tests (no network, no real sources)."""
import copy
import json
from pathlib import Path
import unittest

from src.evidence.ledger import MAX_DEPTH, LedgerError, load

FIXTURE = Path(__file__).with_name("synthetic_ledger.json")
U = "urn:pya:synthetic:"
R = U + "model_release:synthetic-model:1"
REL = U + "release:offline-ledger-1"
SENTINEL = "urn:pya:synthetic:private-sentinel-3749"


def bundle():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def claim(data, number):
    return next(c for c in data["claims"] if c["claim_id"] == f"{R}:claim:{number}")


def calc(number, path, inputs, cls="Estimate", value_type="unknown", **extra):
    value = {"schema_version": "0.1-draft", "synthetic": True, "claim_id": f"{R}:claim:{number}",
             "record_id": R, "path": path, "value_type": value_type, "evidence_class": cls,
             "basis": {"reference_kind": "calculation", "rule_id": U + "rule:test",
                       "rule_version": "0.1.0", "input_claim_ids": inputs},
             "conditions": [], "review": {"state": "unreviewed"}}
    if value_type == "unknown":
        value["unknown_reason"] = "Synthetic test value."
    value.update(extra)
    return value


class TraversalTests(unittest.TestCase):
    def test_every_release_field_resolves_to_complete_evidence(self):
        traces = load(bundle()).trace_release(REL)
        self.assertEqual(len(traces), 4)
        for trace in traces:
            with self.subTest(path=trace["path"]):
                self.assertEqual(trace["release_id"], REL)
                self.assertTrue(trace["observations"])
                for obs in trace["observations"]:
                    self.assertTrue(obs["source"]["source_id"].startswith(U))
                    self.assertRegex(obs["content_sha256"], r"^[0-9a-f]{64}$")
                    self.assertTrue(obs["captured_at"].endswith("Z"))
                self.assertIn(trace["claim_id"], trace["reviews"])

    def test_outputs_never_clear_rights_publication_or_confidence(self):
        for trace in load(bundle()).trace_release(REL):
            self.assertIs(trace["synthetic"], True)
            self.assertIs(trace["publication_eligible"], False)
            self.assertIs(trace["rights_cleared"], False)
            self.assertEqual(trace["confidence"], "not_assessed")

    def test_missing_source_use_decision_keeps_rights_unknown(self):
        trace = load(bundle()).trace(REL, R, "evidence.energy_per_token")
        self.assertEqual(trace["rights_status"], "unknown")
        trace = load(bundle()).trace(REL, R, "spec.context_tokens")
        self.assertEqual(trace["rights_status"], "synthetic_decision_referenced")

    def test_calculation_lineage_links_inputs_rule_and_output(self):
        trace = load(bundle()).trace(REL, R, "spec.context_ktokens")
        self.assertEqual(trace["reference_kind"], "calculation")
        self.assertEqual(trace["value"], "4.096")
        step = trace["transformations"][0]
        self.assertEqual(step["rule_version"], "0.1.0")
        self.assertEqual(step["input_claim_ids"], [f"{R}:claim:1"])
        self.assertEqual([o["reference_kind"] for o in trace["observations"]], ["copied_fact"])

    def test_reference_kinds_stay_distinct(self):
        ledger = load(bundle())
        kinds = {t["path"]: t["reference_kind"] for t in ledger.trace_release(REL)}
        self.assertEqual(kinds["spec.context_tokens"], "copied_fact")
        self.assertEqual(kinds["perf.tokens_per_second"], "reproduced_observation")
        self.assertEqual(kinds["spec.context_ktokens"], "calculation")
        vendor = [c for c in ledger.claims_for(R, "spec.context_tokens")
                  if c["basis"]["reference_kind"] == "vendor_claim"]
        self.assertEqual(vendor[0]["evidence_class"], "Vendor claim")

    def test_conflicting_sources_are_kept(self):
        ledger = load(bundle())
        values = sorted(c["value"] for c in ledger.claims_for(R, "spec.context_tokens"))
        self.assertEqual(values, [4096, 8192])
        trace = ledger.trace(REL, R, "spec.context_tokens")
        self.assertEqual(trace["conflicting_claim_ids"], [f"{R}:claim:2"])

    def test_unknown_stays_unknown(self):
        trace = load(bundle()).trace(REL, R, "evidence.energy_per_token")
        self.assertEqual(trace["value_type"], "unknown")
        self.assertNotIn("value", trace)
        self.assertTrue(trace["unknown_reason"])

    def test_outputs_do_not_alias_ledger_state(self):
        ledger = load(bundle())
        first = ledger.trace(REL, R, "spec.context_tokens")
        first["observations"][0]["source"]["source_id"] = "changed"
        first["reviews"].clear()
        again = ledger.trace(REL, R, "spec.context_tokens")
        self.assertTrue(again["observations"][0]["source"]["source_id"].startswith(U))
        self.assertTrue(again["reviews"])

    def test_diamond_lineage_counts_each_claim_once(self):
        data = bundle()
        data["claims"].append(calc("7", "spec.a", [f"{R}:claim:1"], "Primary documentation", "integer", value=1))
        data["claims"].append(calc("8", "spec.b", [f"{R}:claim:1"], "Primary documentation", "integer", value=2))
        data["claims"].append(calc("9", "spec.c", [f"{R}:claim:7", f"{R}:claim:8"], "Primary documentation",
                                   "integer", value=3))
        data["release_fields"].append({"release_id": REL, "record_id": R, "path": "spec.c",
                                       "claim_id": f"{R}:claim:9"})
        trace = load(data).trace(REL, R, "spec.c")
        self.assertEqual(len(trace["observations"]), 1)
        self.assertEqual(len(trace["transformations"]), 3)


class RejectionTests(unittest.TestCase):
    def assert_rejected(self, data, text):
        with self.assertRaises(LedgerError) as ctx:
            load(data)
        self.assertIn(text, str(ctx.exception))
        self.assertNotIn("private-sentinel", str(ctx.exception))
        return ctx.exception

    def test_missing_observation(self):
        data = bundle()
        claim(data, 1)["basis"]["observation_id"] = SENTINEL
        self.assert_rejected(data, "missing observation")

    def test_wrong_source(self):
        data = bundle()
        claim(data, 1)["basis"]["source_id"] = SENTINEL
        self.assert_rejected(data, "wrong source")

    def test_mismatched_hash(self):
        data = bundle()
        claim(data, 1)["basis"]["content_sha256"] = "0" * 64
        self.assert_rejected(data, "digest does not match")

    def test_missing_input_claim(self):
        data = bundle()
        claim(data, 4)["basis"]["input_claim_ids"] = [SENTINEL]
        self.assert_rejected(data, "missing input claim")

    def test_release_field_rejects_invalid_release_ids(self):
        for release_id in ("offline-test-release", U, U + "a" * 142):
            with self.subTest(release_id=release_id):
                data = bundle()
                data["release_fields"][0]["release_id"] = release_id
                error = self.assert_rejected(data, "invalid synthetic release field")
                self.assertEqual(str(error), "invalid synthetic release field")

    def test_release_field_with_missing_claim(self):
        data = bundle()
        data["release_fields"][0]["claim_id"] = SENTINEL
        self.assert_rejected(data, "missing claim")

    def test_release_field_with_other_field_claim(self):
        data = bundle()
        data["release_fields"][0]["claim_id"] = f"{R}:claim:3"
        self.assert_rejected(data, "does not match")

    def test_vendor_claim_cannot_be_relabelled(self):
        for cls in ("Primary documentation", "Independent measurement"):
            with self.subTest(cls=cls):
                data = bundle()
                claim(data, 2)["evidence_class"] = cls
                self.assert_rejected(data, "evidence class")
        data = bundle()
        claim(data, 2)["basis"]["reference_kind"] = "copied_fact"
        self.assert_rejected(data, "evidence class")

    def test_copied_document_is_not_a_reproduction(self):
        data = bundle()
        claim(data, 1)["basis"]["reference_kind"] = "reproduced_observation"
        self.assert_rejected(data, "evidence class")

    def test_calculation_cannot_launder_or_mix_classes(self):
        data = bundle()
        data["claims"].append(calc("7", "spec.mix", [f"{R}:claim:1", f"{R}:claim:2"],
                                   "Primary documentation", "integer", value=1))
        self.assert_rejected(data, "evidence classes")
        data = bundle()
        data["claims"].append(calc("7", "spec.up", [f"{R}:claim:2"], "Independent measurement",
                                   "integer", value=1))
        self.assert_rejected(data, "evidence classes")

    def test_independent_calculation_needs_two_distinct_observations(self):
        data = bundle()
        second = copy.deepcopy(claim(data, 3))
        second["claim_id"] = f"{R}:claim:7"
        second["path"] = "perf.tokens_per_second_again"
        data["claims"].append(second)
        data["claims"].append(calc("8", "perf.same_lineage", [f"{R}:claim:3", f"{R}:claim:7"],
                                   "Independent measurement", "integer", value=1))
        self.assert_rejected(data, "two distinct observations")

    def test_independent_calculation_with_two_observations_is_accepted(self):
        data = bundle()
        second_obs = copy.deepcopy(data["observations"][2])
        second_obs["observation_id"] = U + "observation:bench-run:2"
        data["observations"].append(second_obs)
        second = copy.deepcopy(claim(data, 3))
        second["claim_id"] = f"{R}:claim:7"
        second["path"] = "perf.tokens_per_second_again"
        second["basis"]["observation_id"] = second_obs["observation_id"]
        data["claims"].append(second)
        data["claims"].append(calc("8", "perf.two_runs", [f"{R}:claim:3", f"{R}:claim:7"],
                                   "Independent measurement", "integer", value=1))
        load(data)

    def test_copied_fact_cannot_be_estimate(self):
        data = bundle()
        claim(data, 1)["evidence_class"] = "Estimate"
        data["observations"][0]["evidence_class"] = "Estimate"
        self.assert_rejected(data, "reference kind")

    def test_kind_and_observation_class_errors_differ(self):
        data = bundle()
        claim(data, 1)["basis"]["reference_kind"] = "reproduced_observation"
        kind_text = str(self.assert_rejected(data, "reference kind"))
        data = bundle()
        claim(data, 1)["evidence_class"] = "Independent measurement"
        obs_text = str(self.assert_rejected(data, "its observation"))
        self.assertNotEqual(kind_text, obs_text)

    def test_confidence_inside_basis_is_refused(self):
        data = bundle()
        claim(data, 1)["basis"]["confidence"] = "High"
        self.assert_rejected(data, "invalid synthetic claim")

    def test_calculation_from_unknown_input_must_stay_unknown(self):
        data = bundle()
        data["claims"].append(calc("7", "spec.filled", [f"{R}:claim:6"], "Estimate", "integer", value=0))
        self.assert_rejected(data, "stay unknown")

    def test_cycles_and_self_reference(self):
        data = bundle()
        data["claims"].append(calc("7", "spec.self", [f"{R}:claim:7"]))
        self.assert_rejected(data, "references itself")
        data = bundle()
        data["claims"].append(calc("7", "spec.a", [f"{R}:claim:8"]))
        data["claims"].append(calc("8", "spec.b", [f"{R}:claim:7"]))
        self.assert_rejected(data, "cycle")

    def test_depth_limit_is_independent_of_claim_order(self):
        for depth in (MAX_DEPTH - 1, MAX_DEPTH, MAX_DEPTH + 1):
            data = bundle()
            leaf = current = claim(data, 3)
            for n in range(10, 10 + depth):
                current = calc(str(n), f"spec.d{n}", [current["claim_id"]])
                data["claims"].append(current)
            data["release_fields"].append({"release_id": REL, "record_id": R,
                                           "path": current["path"], "claim_id": current["claim_id"]})
            for derived_first in (False, True):
                with self.subTest(depth=depth, derived_first=derived_first):
                    if derived_first:
                        data["claims"].reverse()
                    if depth > MAX_DEPTH:
                        self.assert_rejected(data, "too deep")
                    else:
                        trace = load(data).trace(REL, R, current["path"])
                        self.assertEqual(len(trace["transformations"]), depth)
                        self.assertEqual(trace["observations"][0]["observation_id"],
                                         leaf["basis"]["observation_id"])

    def test_duplicate_identities(self):
        data = bundle()
        data["observations"].append(copy.deepcopy(data["observations"][0]))
        self.assert_rejected(data, "duplicate synthetic observation")
        data = bundle()
        data["claims"].append(copy.deepcopy(data["claims"][0]))
        self.assert_rejected(data, "duplicate synthetic claim")
        data = bundle()
        data["release_fields"].append(copy.deepcopy(data["release_fields"][0]))
        self.assert_rejected(data, "duplicate release field")

    def test_real_or_non_synthetic_inputs_are_rejected(self):
        cases = [
            ("observations", 0, "synthetic", False),
            ("observations", 0, "observation_id", "urn:pya:real:observation:1"),
            ("claims", 0, "synthetic", False),
        ]
        for section, index, key, value in cases:
            with self.subTest(section=section, key=key):
                data = bundle()
                data[section][index][key] = value
                self.assert_rejected(data, "invalid synthetic")
        data = bundle()
        data["observations"][0]["source"]["locator"] = "https://real-vendor.example.com/spec"
        self.assert_rejected(data, "invalid synthetic observation")

    def test_storage_cannot_claim_real_retention(self):
        data = bundle()
        data["observations"][0]["storage"] = {"retention": "permitted", "location_id": U + "storage:x"}
        self.assert_rejected(data, "invalid synthetic observation")

    def test_unknown_value_cannot_carry_a_value(self):
        data = bundle()
        claim(data, 6)["value"] = 0
        self.assert_rejected(data, "invalid synthetic claim")

    def test_confidence_is_not_a_claim_field(self):
        data = bundle()
        claim(data, 1)["confidence"] = "High"
        self.assert_rejected(data, "invalid synthetic claim")

    def test_invalid_capture_time(self):
        data = bundle()
        data["observations"][0]["captured_at"] = "2026-02-30T00:00:00Z"
        self.assert_rejected(data, "capture time")

    def test_errors_have_no_exception_context(self):
        data = bundle()
        data["observations"][0]["captured_at"] = "2026-02-30T00:00:00Z"
        exc = self.assert_rejected(data, "capture time")
        self.assertIsNone(exc.__cause__)
        self.assertIsNone(exc.__context__)

    def test_bad_shapes(self):
        for data in (None, [], {"schema_version": "0.1-draft"},
                     dict(bundle(), extra=1), dict(bundle(), synthetic=False)):
            with self.subTest(data=type(data).__name__):
                with self.assertRaises(LedgerError):
                    load(data)

    def test_unknown_release_field_lookup(self):
        ledger = load(bundle())
        with self.assertRaises(LedgerError):
            ledger.trace(REL, R, "spec.absent")
        with self.assertRaises(LedgerError):
            ledger.trace_release(U + "release:absent")


if __name__ == "__main__":
    unittest.main()
