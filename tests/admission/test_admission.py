"""Adversarial admission cases on synthetic bytes. No rights or acceptance is implied."""
import copy
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator

from src.validation.admission import admit

ROOT = Path(__file__).resolve().parents[2]
AS_OF = "2026-12-01T00:00:00Z"
GOOD = json.loads((ROOT / "examples/synthetic-model.json").read_text())
REPORT_SCHEMA = json.loads((ROOT / "schemas/validation-report.schema.json").read_text())


def dump(value):
    return json.dumps(value).encode()


def codes(report):
    return {f["code"] for f in report["findings"]}


class AdmissionTests(unittest.TestCase):
    def run_case(self, raw, **kw):
        report = admit(raw, as_of=AS_OF, known=kw.pop("known", {}), **kw)
        self.assertEqual(list(Draft202012Validator(REPORT_SCHEMA).iter_errors(report)), [])
        return report

    def mutated(self, fn):
        record = copy.deepcopy(GOOD)
        fn(record)
        return dump(record)

    def test_valid_record_passes_structure_only(self):
        report = self.run_case(dump(GOOD))
        self.assertEqual(report["structural_result"], "pass")
        self.assertEqual(report["gates"]["rights"], "not_evaluated")
        self.assertEqual(report["gates"]["acceptance"], "not_evaluated")
        self.assertEqual(report["catalog_authority"], "none")
        self.assertFalse(report["publication_eligible"])

    def test_raw_rejections_before_decoding(self):
        raw_cases = {
            "duplicate key": b'{"id":"a","id":"b"}',
            "bad utf8": b'{"id":"\xff"}',
            "truncated": b'{"id":',
            "nan": b'{"id":NaN}',
            "deep": b"[" * 200 + b"]" * 200,
            "huge": b'{"id":"' + b"a" * 300_000 + b'"}',
        }
        for name, raw in raw_cases.items():
            with self.subTest(name):
                report = self.run_case(raw)
                self.assertEqual(report["structural_result"], "fail")
                self.assertEqual(codes(report), {"unsafe_json"})

    def test_fractional_and_exponent_numbers_are_never_decoded(self):
        raw = dump(GOOD).replace(b'"value": 4096', b'"value": 0.1000000000000000055511151231257827')
        self.assertIn(b"0.1000000000000000055511151231257827", raw)
        self.assertEqual(codes(self.run_case(raw)), {"json_fraction_or_exponent_number"})
        raw = dump(GOOD).replace(b'"value": 4096', b'"value": 4.096e3')
        self.assertEqual(codes(self.run_case(raw)), {"json_fraction_or_exponent_number"})

    def test_version_and_unknown_fields(self):
        report = self.run_case(self.mutated(lambda r: r.update(schema_version="catalog-pipeline-draft-9.9.9")))
        self.assertEqual(codes(report), {"unsupported_wire_version"})
        report = self.run_case(self.mutated(lambda r: r.update(surprise="x")))
        self.assertEqual(codes(report), {"schema_additional_properties"})
        report = self.run_case(self.mutated(lambda r: r["claims"][0].update(surprise="x")))
        self.assertEqual(report["gates"]["schema"], "fail")
        self.assertEqual(self.run_case(b"[]")["structural_result"], "fail")

    def test_malformed_decimals(self):
        for bad in ("1,5", "01.5", "1e5", " 1.5", "1.5\n", "NaN", "", "+1"):
            def edit(record, bad=bad):
                claim = record["claims"][0]
                claim.update(value_type="decimal", value=bad, unit="tokens")
            with self.subTest(bad=bad):
                self.assertEqual(self.run_case(self.mutated(edit))["gates"]["schema"], "fail")

        def good(record):
            record["claims"][0].update(value_type="decimal", value="1.50")
        report = self.run_case(self.mutated(good))
        self.assertEqual(report["structural_result"], "pass")  # unit "tokens" is present

        def no_unit(record):
            claim = record["claims"][0]
            claim.update(value_type="decimal", value="1.50")
            del claim["unit"]
        self.assertEqual(codes(self.run_case(self.mutated(no_unit))), {"decimal_without_unit"})

    def test_wrong_kind_conflicts_and_time(self):
        def rels(record):
            record["relationships"] = [
                {"relation": "cites", "target_id": "urn:pya:synthetic:x:1", "target_revision": 1},
                {"relation": "supersedes", "target_id": "urn:pya:synthetic:x:2", "target_revision": 3},
                {"relation": "documents", "target_id": "urn:pya:synthetic:x:9", "target_revision": 1},
                {"relation": "documents", "target_id": record["id"], "target_revision": 1},
            ]
        known = {"urn:pya:synthetic:x:1": ("dataset", 1), "urn:pya:synthetic:x:2": ("model_release", 2)}
        report = self.run_case(self.mutated(rels), known=known)
        self.assertEqual(codes(report), {"wrong_entity_kind", "target_revision_mismatch", "target_not_found", "self_reference"})
        self.assertEqual(report["gates"]["semantic"], "fail")

        def future(record):
            record["claims"][0]["sources"][0]["observed_at"] = "2027-01-01T00:00:00Z"
        self.assertEqual(codes(self.run_case(self.mutated(future))), {"observed_after_as_of"})

        def dup(record):
            record["claims"].append(copy.deepcopy(record["claims"][0]))
        self.assertTrue({"duplicate_claim_path", "duplicate_identity"} <= codes(self.run_case(self.mutated(dup))))

    def test_unresolved_relationships_are_unknown_not_pass(self):
        def rels(record):
            record["relationships"] = [{"relation": "documents", "target_id": "urn:pya:synthetic:x:9", "target_revision": 1}]
        report = admit(self.mutated(rels), as_of=AS_OF)
        self.assertEqual(report["gates"]["semantic"], "unknown")
        self.assertEqual(report["structural_result"], "fail")

    def test_reports_do_not_echo_submitted_values(self):
        def secret(record):
            record["surprise-SECRETKEY"] = "SECRETVALUE"
            record["display_name"] = ""
        text = json.dumps(self.run_case(self.mutated(secret)))
        self.assertNotIn("SECRET", text)

    def test_bad_call_shapes(self):
        with self.assertRaises(TypeError):
            admit("{}", as_of=AS_OF)
        with self.assertRaises(ValueError):
            admit(b"{}", as_of="2026-12-01")

    def test_json_null_fails_schema_without_crashing(self):
        report = self.run_case(b"null")
        self.assertEqual(report["structural_result"], "fail")
        self.assertEqual(report["gates"]["schema"], "fail")
        self.assertEqual(report["gates"]["semantic"], "not_evaluated")
        self.assertEqual(report["gates"]["evidence"], "not_evaluated")
        self.assertEqual(codes(report), {"schema_type"})

    def test_more_than_25_schema_errors_sets_findings_truncated(self):
        def many_bad_claims(record):
            bad_claim = copy.deepcopy(record["claims"][0])
            bad_claim["path"] = "INVALID"
            record["claims"] = [copy.deepcopy(bad_claim) for _ in range(30)]
        report = self.run_case(self.mutated(many_bad_claims))
        self.assertEqual(report["gates"]["schema"], "fail")
        self.assertEqual(len(report["findings"]), 25)
        self.assertTrue(report["findings_truncated"])

    def test_malformed_known_index_or_entry_fails_semantic_without_crashing(self):
        def with_rel(record):
            record["relationships"] = [{"relation": "documents", "target_id": "urn:pya:synthetic:x:1", "target_revision": 1}]
        for bad_known in ("not-a-mapping", ["bad"], 123):
            with self.subTest(bad_known=bad_known):
                report = self.run_case(self.mutated(with_rel), known=bad_known)
                self.assertEqual(report["gates"]["semantic"], "fail")
                self.assertIn("known_index_invalid", codes(report))
        for bad_entry in ("bad", ("paper",), ("paper", 1, "extra"), (123, 1), ("paper", "1"), ("paper", True)):
            with self.subTest(bad_entry=bad_entry):
                report = self.run_case(self.mutated(with_rel), known={"urn:pya:synthetic:x:1": bad_entry})
                self.assertEqual(report["gates"]["semantic"], "fail")
                self.assertIn("known_target_invalid", codes(report))

    def test_evidence_gate_rejects_blank_basis_and_synthetic_reproduction(self):
        def reproduced(record):
            record["claims"][0]["evidence"]["verification"] = "independently_reproduced"
        r1 = self.run_case(self.mutated(reproduced))
        self.assertEqual(r1["gates"]["schema"], "pass")
        self.assertEqual(r1["gates"]["evidence"], "fail")
        self.assertEqual(codes(r1), {"synthetic_claim_cannot_be_reproduced"})

        def blank_basis(record):
            record["claims"][0]["evidence"]["basis"] = "   "
        r2 = self.run_case(self.mutated(blank_basis))
        self.assertEqual(r2["gates"]["evidence"], "fail")
        self.assertEqual(codes(r2), {"evidence_basis_blank"})

        def bad_receipt(record):
            record["claims"][0]["evidence"]["receipt_ref"] = "urn:pya:real:receipt:1"
        r3 = self.run_case(self.mutated(bad_receipt))
        self.assertEqual(r3["gates"]["evidence"], "fail")
        self.assertEqual(codes(r3), {"evidence_receipt_not_synthetic"})

        def confident_unknown(record):
            record["claims"][1]["evidence"]["confidence"] = "High"
        r4 = self.run_case(self.mutated(confident_unknown))
        self.assertEqual(r4["gates"]["evidence"], "fail")
        self.assertEqual(codes(r4), {"unknown_claim_must_be_unverified"})

    def test_report_schema_rejects_contradictory_failing_reports(self):
        validator = Draft202012Validator(REPORT_SCHEMA)
        base_fail = self.run_case(b"null")
        # 1. schema pass with schema finding
        r1 = copy.deepcopy(base_fail)
        r1["gates"].update({"schema": "pass", "semantic": "fail", "evidence": "pass"})
        self.assertTrue(list(validator.iter_errors(r1)))
        # 2. schema fail with semantic pass
        r2 = copy.deepcopy(base_fail)
        r2["gates"]["semantic"] = "pass"
        self.assertTrue(list(validator.iter_errors(r2)))
        # 3. structural_result fail with all gates pass
        r3 = copy.deepcopy(self.run_case(dump(GOOD)))
        r3["structural_result"] = "fail"
        self.assertTrue(list(validator.iter_errors(r3)))
        # 4. evidence fail with no findings and findings_truncated=False
        r4 = copy.deepcopy(base_fail)
        r4["gates"].update({"schema": "pass", "semantic": "pass", "evidence": "fail"})
        r4["findings"] = []
        self.assertTrue(list(validator.iter_errors(r4)))
        # 5. evidence pass with evidence finding
        r5 = copy.deepcopy(base_fail)
        r5["gates"].update({"schema": "pass", "semantic": "fail", "evidence": "pass"})
        r5["findings"] = [{"gate": "semantic", "code": "self_reference", "path": "/relationships/0"},
                          {"gate": "evidence", "code": "evidence_basis_blank", "path": "/claims/0/evidence/basis"}]
        self.assertTrue(list(validator.iter_errors(r5)))

    def test_source_uri_format_is_enforced(self):
        for good_url in (
            "https://example.invalid/synthetic/fictional-lab",
            "https://example.invalid:8443/synthetic/model?v=1#frag",
            "https://example.invalid/synthetic/%7Euser/model%20card?q=1%2B2#sec%3A1",
            "https://[::1]:8443/synthetic/ipv6",
            "urn:pya:synthetic:source:1",
        ):
            with self.subTest(good_url=good_url):
                report = self.run_case(self.mutated(lambda r, u=good_url: r["claims"][0]["sources"][0].update(url=u)))
                self.assertEqual(report["structural_result"], "pass")
        for bad_url in (
            "not-a-url",
            "example.invalid/no-scheme",
            "https://",
            "https://example.invalid/has space",
            "https://example.invalid:badport/path",
            "https://example.invalid:65536/path",
            "https://example.invalid:" + ("9" * 5000) + "/path",
            "https://example.invalid:99999/path",
            "https://example.invalid/bad%ZZescape",
            "https://example.invalid/truncated%2",
            "https://example.invalid/trailing%",
            "https://example.invalid/path?q=%2G",
            "https://example.invalid/path#frag%2",
            "https://user%ZZ@example.invalid/path",
            "https://bad%ZZhost.invalid/path",
            "https://[not-ipv6]/path",
            "https://example.invalid/a#b#c",
        ):
            with self.subTest(bad_url=bad_url):
                report = self.run_case(self.mutated(lambda r, u=bad_url: r["claims"][0]["sources"][0].update(url=u)))
                self.assertEqual(report["gates"]["schema"], "fail")
                self.assertIn("schema_format", codes(report))

    def test_utc_second_requires_uppercase_t_and_ascii_digits(self):
        for bad_ts in (
            "2026-12-01 00:00:00Z",
            "2026-12-01t00:00:00Z",
            "2026-12-01_00:00:00Z",
            "2026-02-30T00:00:00Z",
        ):
            with self.subTest(bad_ts=bad_ts):
                with self.assertRaises(ValueError):
                    admit(dump(GOOD), as_of=bad_ts)
                report = self.run_case(
                    self.mutated(lambda r, ts=bad_ts: r["claims"][0]["sources"][0].update(observed_at=ts)),
                )
                self.assertEqual(report["gates"]["semantic"], "fail")
                self.assertIn("instant_not_utc_second", codes(report))


if __name__ == "__main__":
    unittest.main()
