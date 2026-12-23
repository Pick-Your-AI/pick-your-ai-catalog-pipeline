"""Synthetic tests for CP-03.03 publication projections. No real source or notice."""
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator

from src.policy.projection import (CHANNEL_OPERATION, ProjectionError, compress, decompress,
                                   project, verify_notices)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((ROOT / "schemas" / "publication-projection.schema.json").read_text())
# Copied from OPERATIONS in src/policy/source_use.py on branch
# contrib/AIalliAI/cp03-source-use-registry (CP-03.01, draft PR #135, head
# 97080a2). PR #135 is not merged. Re-check this copy when PR #135 merges.
# The legacy list in schemas/v0.1/source-use-decision.schema.json is NOT the
# evaluator's vocabulary.
CP0301_OPERATIONS = (
    "retrieve", "store", "internal_use", "commercial_display", "cache", "export", "redistribute",
)
U = "urn:pya:synthetic:"
AS_OF = "2026-01-01T00:00:00Z"
NOTICE = {"credit": "Synthetic Alpha", "link": "https://example.invalid/synthetic/alpha",
          "license": "Synthetic terms r1", "change_indication": "Values were reformatted."}
NOTICES = {(U + "decision:a", "n1"): NOTICE}


# One shared list: every link here must be refused by project() and by the schema.
BAD_LINKS = ("https://", "https:///path", "https://:443/path", "https://user@/path",
             "https://example.invalid/x ", "https://example.invalid/x\n",
             "https://example.invalid:bad/x", "http://example.invalid/x",
             "https://example.invalid:/path", "https://@example.invalid/",
             "https://a@b@example.invalid/")

class Verdict:
    def __init__(self, allowed, refs=(), notice_ids=()):
        self.allowed, self.reasons = allowed, ()
        self.decision_refs, self.notice_ids = tuple(refs), tuple(notice_ids)


class Decider:
    """Allows only the (operation, field path) pairs listed. Records every request."""

    def __init__(self, allow):
        self.allow, self.seen = set(allow), []

    def __call__(self, request):
        self.seen.append(request)
        path = request["fields"][0]["path"]
        if (request["operation"], path) in self.allow:
            return Verdict(True, [(U + "decision:a", 1)], [(U + "decision:a", "n1")])
        return Verdict(False)


def field(path, sources=None, derived_from=(), mandatory=False, value="v"):
    return {"path": path, "value": value, "derived_from": list(derived_from), "mandatory": mandatory,
            "sources": [{"source_id": U + "source:a", "material_id": U + "material:m"}]
            if sources is None else sources}


def record(*fields):
    return {"record_id": U + "rec:1", "product_id": U + "product:p", "fields": list(fields)}


def build(fields, channel="public_web_display", allow=None, notices=NOTICES):
    ops = CHANNEL_OPERATION[channel]
    decider = Decider(allow if allow is not None else [(op, f["path"]) for op in ops for f in fields])
    return project(record(*fields), channel, AS_OF, notices, decider), decider


class EvaluatorShaped:
    """Shaped like CP-03.01 ``evaluate`` with a fully permissive registry.

    Like that evaluator, it denies any operation outside its OPERATIONS list.
    """

    def __init__(self):
        self.seen = []

    def __call__(self, request):
        self.seen.append(request)
        if request["operation"] not in CP0301_OPERATIONS:
            return Verdict(False)
        return Verdict(True, [(U + "decision:a", 1)], [(U + "decision:a", "n1")])


class ChannelMappingTest(unittest.TestCase):
    def test_every_mapped_operation_is_a_cp0301_operation(self):
        for channel, operations in CHANNEL_OPERATION.items():
            self.assertIs(type(operations), tuple, channel)
            self.assertTrue(operations, channel)
            self.assertEqual(len(operations), len(set(operations)), channel)
            self.assertLessEqual(set(operations), set(CP0301_OPERATIONS), channel)

    def test_permissive_cp0301_shaped_decider_publishes_on_every_channel(self):
        for channel in CHANNEL_OPERATION:
            decider = EvaluatorShaped()
            p = project(record(field("a")), channel, AS_OF, NOTICES, decider)
            self.assertEqual([f["path"] for f in p["fields"]], ["a"], channel)
            self.assertEqual(p["withheld"], [], channel)
            self.assertEqual(sorted(r["operation"] for r in decider.seen),
                             sorted(CHANNEL_OPERATION[channel]), channel)

    def test_every_mapped_operation_must_be_allowed(self):
        # Fail closed: allowing all but one mapped operation is not enough.
        for channel, operations in CHANNEL_OPERATION.items():
            for missing in operations:
                allow = [(op, "a") for op in operations if op != missing]
                p, _ = build([field("a")], channel, allow=allow)
                self.assertEqual(p["fields"], [], (channel, missing))
                self.assertEqual(p["withheld"],
                                 [{"path": "a", "reasons": ["not_permitted_for_channel"]}])


class ProjectionTest(unittest.TestCase):
    def assert_schema(self, projection):
        self.assertEqual(list(Draft202012Validator(SCHEMA).iter_errors(projection)), [])

    def test_permitted_fields_published_with_notices(self):
        p, _ = build([field("a"), field("b")])
        self.assert_schema(p)
        self.assertEqual([f["path"] for f in p["fields"]], ["a", "b"])
        self.assertEqual(p["fields"][0]["decision_refs"], [[U + "decision:a", 1]])
        self.assertEqual(p["notices"][0]["credit"], "Synthetic Alpha")
        self.assertEqual(p["withheld"], [])

    def test_each_field_is_decided_with_only_its_own_sources(self):
        other = [{"source_id": U + "source:b", "material_id": U + "material:n"}]
        _, decider = build([field("a"), field("b", sources=other)])
        self.assertEqual({str(r["fields"][0]["sources"]) for r in decider.seen
                          if r["fields"][0]["path"] == "b"}, {str(other)})
        self.assertTrue(all(len(r["fields"]) == 1 for r in decider.seen))

    def test_unpermitted_field_is_withheld_not_published(self):
        p, _ = build([field("a"), field("b")], allow=[("commercial_display", "a")])
        self.assert_schema(p)
        self.assertEqual([f["path"] for f in p["fields"]], ["a"])
        self.assertEqual(p["withheld"], [{"path": "b", "reasons": ["not_permitted_for_channel"]}])

    def test_channels_are_separate(self):
        allow = [("commercial_display", "a")]
        shown, _ = build([field("a")], "public_web_display", allow)
        bundled, _ = build([field("a")], "browser_bundled_json", allow)
        export, _ = build([field("a")], "downloadable_export", allow)
        api, _ = build([field("a")], "api_delivery", allow)
        self.assertEqual(len(shown["fields"]), 1)
        for other in (bundled, export, api):
            self.assertEqual(other["fields"], [])
            self.assertEqual(len(other["withheld"]), 1)

    def test_mandatory_field_withheld_rejects_record(self):
        with self.assertRaises(ProjectionError) as ctx:
            build([field("a", mandatory=True), field("b")], allow=[("commercial_display", "b")])
        self.assertEqual(str(ctx.exception), "mandatory_field_withheld")

    def test_derived_field_needs_its_inputs(self):
        derived = field("total", derived_from=["a"])
        p, _ = build([field("a"), derived], allow=[("commercial_display", "total")])
        self.assertEqual(p["fields"], [])
        self.assertEqual({w["path"]: w["reasons"] for w in p["withheld"]},
                         {"a": ["not_permitted_for_channel"], "total": ["derived_input_withheld"]})
        p, _ = build([derived, field("a")])
        self.assertEqual(sorted(f["path"] for f in p["fields"]), ["a", "total"])

    def test_derived_cycle_and_bad_reference_reject(self):
        with self.assertRaises(ProjectionError):
            build([field("a", derived_from=["b"]), field("b", derived_from=["a"])])
        with self.assertRaises(ProjectionError):
            build([field("a", derived_from=["zzz"])])
        with self.assertRaises(ProjectionError):
            build([field("a", derived_from=["a"])])

    def test_missing_or_incomplete_notice_withholds_field(self):
        p, _ = build([field("a")], notices={})
        self.assertEqual(p["withheld"][0]["reasons"], ["required_notice_missing_or_incomplete"])
        broken = {(U + "decision:a", "n1"): dict(NOTICE, license="")}
        p, _ = build([field("a")], notices=broken)
        self.assertEqual(p["fields"], [])
        broken = {(U + "decision:a", "n1"): dict(NOTICE, link="http://example.invalid/x")}
        p, _ = build([field("a")], notices=broken)
        self.assertEqual(p["fields"], [])
        for bad_link in BAD_LINKS:
            bad_notices = {(U + "decision:a", "n1"): dict(NOTICE, link=bad_link)}
            with self.subTest(bad_link=bad_link):
                p, _ = build([field("a")], notices=bad_notices)
                self.assertEqual(p["fields"], [])
                self.assertEqual(p["withheld"][0]["reasons"], ["required_notice_missing_or_incomplete"])
                with self.assertRaises(ProjectionError) as ctx:
                    build([field("a", mandatory=True)], notices=bad_notices)
                self.assertEqual(str(ctx.exception), "mandatory_field_withheld")
        for blank_key in ("credit", "license", "change_indication"):
            bad_notices = {(U + "decision:a", "n1"): dict(NOTICE, **{blank_key: "   "})}
            with self.subTest(blank_key=blank_key):
                p, _ = build([field("a")], notices=bad_notices)
                self.assertEqual(p["withheld"][0]["reasons"], ["required_notice_missing_or_incomplete"])

    def test_blank_notice_text_withholds_field_and_fails_schema(self):
        for key in ("credit", "license", "change_indication"):
            with self.subTest(key=key):
                blank = {(U + "decision:a", "n1"): dict(NOTICE, **{key: " \t "})}
                p, _ = build([field("a")], notices=blank)
                self.assertEqual(p["fields"], [])
                self.assertEqual(p["withheld"][0]["reasons"], ["required_notice_missing_or_incomplete"])
                with self.assertRaisesRegex(ProjectionError, "mandatory_field_withheld"):
                    build([field("a", mandatory=True)], notices=blank)

                artifact, _ = build([field("a")])
                artifact["notices"][0][key] = "   "
                self.assertFalse(Draft202012Validator(SCHEMA).is_valid(artifact))

    def test_decision_without_reference_or_error_is_withheld(self):
        def no_refs(request):
            return Verdict(True)
        p = project(record(field("a")), "public_web_display", AS_OF, NOTICES, no_refs)
        self.assertEqual(p["withheld"][0]["reasons"], ["no_decision_reference"])

        def boom(request):
            raise RuntimeError("x")
        p = project(record(field("a")), "public_web_display", AS_OF, NOTICES, boom)
        self.assertEqual(p["fields"], [])

    def test_bad_input_rejects_record(self):
        for bad in ({}, record(field("a"), field("a")), {**record(field("a")), "extra": 1}):
            with self.assertRaises(ProjectionError):
                project(bad, "public_web_display", AS_OF, NOTICES, Decider([]))
        with self.assertRaises(ProjectionError):
            project(record(field("a")), "carrier_pigeon", AS_OF, NOTICES, Decider([]))
        with self.assertRaises(ProjectionError):
            build([field("a", value=float("nan"))])
        for bad_rec in (
            {"record_id": "", "product_id": U + "product:p", "fields": [field("a")]},
            {"record_id": "   ", "product_id": U + "product:p", "fields": [field("a")]},
            {"record_id": U + "rec:1", "product_id": "", "fields": [field("a")]},
            {"record_id": U + "rec:1", "product_id": None, "fields": [field("a")]},
            record(field("")),
            record(field("   ")),
            record(field("a", derived_from=[{}])),
            record(field("a", derived_from=[123])),
            record(field("a", derived_from=[""])),
        ):
            with self.subTest(bad_rec=bad_rec), self.assertRaises(ProjectionError):
                project(bad_rec, "public_web_display", AS_OF, NOTICES, Decider([]))
        for bad_as_of in ("2026-01-01T00:00:00Z\n", "2026-02-30T99:99:99Z",
                          "2026-02-29T00:00:00Z", "not-a-date", None):
            with self.subTest(bad_as_of=bad_as_of), self.assertRaises(ProjectionError):
                project(record(field("a")), "public_web_display", bad_as_of, NOTICES, Decider([]))
        for bad_notices in (None, [], "bad"):
            with self.subTest(bad_notices=bad_notices), self.assertRaises(ProjectionError):
                project(record(field("a")), "public_web_display", AS_OF, bad_notices, Decider([]))
        with self.assertRaises(ProjectionError):
            project(record(field("a")), [], AS_OF, NOTICES, Decider([]))

    def test_schema_rejects_trailing_newline_and_impossible_as_of(self):
        valid, _ = build([field("a")])
        self.assert_schema(valid)
        for bad_as_of in ("2026-01-01T00:00:00Z\n", "2026-02-30T99:99:99Z",
                          "2026-04-31T00:00:00Z", "2026-01-01T24:00:00Z"):
            bad = dict(valid, as_of=bad_as_of)
            with self.subTest(bad_as_of=bad_as_of):
                self.assertTrue(list(Draft202012Validator(SCHEMA).iter_errors(bad)))
        for bad_link in BAD_LINKS:
            bad = json.loads(json.dumps(valid))
            bad["notices"][0]["link"] = bad_link
            with self.subTest(bad_link=bad_link):
                self.assertTrue(list(Draft202012Validator(SCHEMA).iter_errors(bad)))


class LinkPatternParityTest(unittest.TestCase):
    def test_module_link_pattern_matches_schema(self):
        from src.policy.projection import LINK_PATTERN
        self.assertEqual(LINK_PATTERN,
                         SCHEMA["properties"]["notices"]["items"]["properties"]["link"]["pattern"])


class NoticeSurvivalTest(unittest.TestCase):
    def setUp(self):
        self.p, _ = build([field("a")])

    def test_compressed_and_cached_copies_keep_notices(self):
        self.assertEqual(verify_notices(self.p, decompress(compress(self.p))), [])
        cached = json.loads(json.dumps(self.p))
        self.assertEqual(verify_notices(self.p, cached), [])

    def test_missing_or_changed_notice_is_caught(self):
        stripped = dict(self.p, notices=[])
        self.assertEqual(verify_notices(self.p, stripped), ["notice_missing"])
        for key in ("credit", "link", "license"):
            changed = json.loads(json.dumps(self.p))
            changed["notices"][0][key] = changed["notices"][0][key] + "x"
            self.assertEqual(verify_notices(self.p, changed), [f"notice_{key}_changed"])
        self.assertEqual(verify_notices(self.p, {}), ["artifact_has_no_notices"])

    def test_translation_requires_visible_change_text(self):
        translated = json.loads(json.dumps(self.p))
        translated["notices"][0]["change_indication"] = " \t "
        self.assertEqual(verify_notices(self.p, translated, translated=True),
                         ["notice_change_indication_missing"])

    def test_translation_may_change_only_the_change_text(self):
        translated = json.loads(json.dumps(self.p))
        translated["notices"][0]["change_indication"] = "Translated text."
        self.assertEqual(verify_notices(self.p, translated, translated=True), [])
        self.assertEqual(verify_notices(self.p, translated), ["notice_change_indication_changed"])
        translated["notices"][0]["change_indication"] = ""
        self.assertEqual(verify_notices(self.p, translated, translated=True),
                         ["notice_change_indication_missing"])
        for blank in ("   ", "\t\n"):
            translated["notices"][0]["change_indication"] = blank
            with self.subTest(blank=blank):
                self.assertEqual(verify_notices(self.p, translated, translated=True),
                                 ["notice_change_indication_missing"])
        translated["notices"][0]["credit"] = "Translated credit"
        self.assertIn("notice_credit_changed", verify_notices(self.p, translated, translated=True))

    def test_malformed_or_duplicate_notices_fail_closed_without_raising(self):
        for bad_notices in ([None], ["bad"], [{"decision_id": [], "notice_id": "n1"}],
                            [{"decision_id": U + "decision:a", "notice_id": {}}]):
            with self.subTest(bad_notices=bad_notices):
                self.assertEqual(verify_notices(self.p, {"notices": bad_notices}),
                                 ["notice_entry_invalid"])
        tampered = json.loads(json.dumps(self.p["notices"][0]))
        tampered["credit"] = "Tampered Credit"
        valid_dup = json.loads(json.dumps(self.p["notices"][0]))
        self.assertEqual(verify_notices(self.p, {"notices": [tampered, valid_dup]}),
                         ["duplicate_notice"])


if __name__ == "__main__":
    unittest.main()
