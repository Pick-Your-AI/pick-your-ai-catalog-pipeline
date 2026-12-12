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


if __name__ == "__main__":
    unittest.main()
