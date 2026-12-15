"""Tests for the synthetic CP-09.04 comparison eligibility draft."""
import copy
from decimal import localcontext
import unittest

from jsonschema import Draft202012Validator

from src.measurements.comparability import ComparabilityError, _schema, compare, rank_set


def m(name, low, high, **over):
    base = {
        "measurement_id": "urn:pya:synthetic:measurement:" + name,
        "ranking_scope": "model_benchmark", "state": "measured",
        "evidence_label": "independent_measurement", "review": "independently_reviewed",
        "task_id": "urn:pya:synthetic:task:one", "dataset_id": "urn:pya:synthetic:dataset:one",
        "dataset_version": "v1", "hardware_id": "urn:pya:synthetic:hardware:one",
        "precision": "fp16", "workload_id": "urn:pya:synthetic:workload:one",
        "metric_id": "urn:pya:synthetic:metric:throughput",
        "unit": "tokens/s", "measurement_scope": "end-to-end",
        "direction": "higher_is_better",
        "low": low, "high": high, "n_runs": 5, "confidence_level": "0.95",
        "display_use": "permitted", "excluded_configurations": [],
    }
    base.update(over)
    return base


def absent(name, **over):
    return m(name, None, None, state="unknown", n_runs=None, confidence_level=None, **over)


class CompareTests(unittest.TestCase):
    def test_compatible_and_separated_gives_order(self):
        result = compare(m("a", "100", "110"), m("b", "50", "60"), "urn:pya:synthetic:cmp:1")
        self.assertEqual((result["verdict"], result["relation"], result["reasons"]),
                         ("compatible", "first_better", []))
        self.assertEqual(result["subjects"][0]["confidence_level"], "0.95")
        self.assertIs(result["publication_eligible"], False)

    def test_lower_is_better_reverses_order(self):
        a = m("a", "100", "110", direction="lower_is_better")
        b = m("b", "50", "60", direction="lower_is_better")
        self.assertEqual(compare(a, b, "urn:pya:synthetic:cmp:2")["relation"], "second_better")

    def test_lower_is_better_preserves_exact_decimal_endpoints(self):
        first = "100000000000000000.000000000000000001"
        second = "100000000000000000.000000000000000002"
        a = m("a", first, first, direction="lower_is_better")
        b = m("b", second, second, direction="lower_is_better")
        with localcontext() as context:
            context.prec = 6
            result = compare(a, b, "urn:pya:synthetic:cmp:20")
        self.assertEqual((result["verdict"], result["relation"]), ("compatible", "first_better"))

    def test_overlap_is_a_tie_not_an_order(self):
        result = compare(m("a", "100", "110"), m("b", "105", "120"), "urn:pya:synthetic:cmp:3")
        self.assertEqual((result["verdict"], result["relation"]), ("compatible", "indistinguishable"))

    def test_each_differing_condition_is_incompatible(self):
        cases = {
            "task:differs": {"task_id": "urn:pya:synthetic:task:two"},
            "dataset:differs": {"dataset_version": "v2"},
            "hardware:differs": {"hardware_id": "urn:pya:synthetic:hardware:two"},
            "precision:differs": {"precision": "int8"},
            "workload:differs": {"workload_id": "urn:pya:synthetic:workload:two"},
            "metric:differs": {"metric_id": "urn:pya:synthetic:metric:latency"},
            "unit:differs": {"unit": "requests/s"},
            "measurement_scope:differs": {"measurement_scope": "decode-only"},
            "direction:differs": {"direction": "lower_is_better"},
            "evidence_label:differs": {"evidence_label": "vendor_claim"},
            "statistic:differs": {"confidence_level": "0.9"},
        }
        for reason, over in cases.items():
            result = compare(m("a", "100", "110"), m("b", "50", "60", **over), "urn:pya:synthetic:cmp:4")
            self.assertEqual(result["verdict"], "incompatible", reason)
            self.assertIn(reason, result["reasons"])
            self.assertEqual(result["relation"], "not_assessed")

    def test_unknown_condition_is_insufficient_not_incompatible(self):
        for field, reason in (("hardware_id", "hardware:unknown"), ("precision", "precision:unknown"),
                              ("dataset_version", "dataset:unknown"), ("direction", "direction:unknown"),
                              ("unit", "unit:unknown"), ("measurement_scope", "measurement_scope:unknown")):
            values = ("unknown",) if field == "direction" else (
                (None, "unknown", "Unknown", "UNKNOWN") if field == "unit"
                else ((None, "unknown") if field == "measurement_scope" else (None,))
            )
            for value in values:
                with self.subTest(field=field, value=value):
                    result = compare(m("a", "100", "110"), m("b", "50", "60", **{field: value}), "urn:pya:synthetic:cmp:5")
                    self.assertEqual(result["verdict"], "insufficient_evidence", field)
                    self.assertEqual(result["relation"], "not_assessed")
                    self.assertIn(reason, result["reasons"])

    def test_mixed_case_unknown_unit_sentinel_never_compares_or_ranks(self):
        for first_unit, second_unit in (("Unknown", "Unknown"), ("Unknown", "UNKNOWN"), ("UNKNOWN", "tokens/s")):
            with self.subTest(first_unit=first_unit, second_unit=second_unit):
                pair = compare(
                    m("a", "100", "110", unit=first_unit),
                    m("b", "50", "60", unit=second_unit),
                    "urn:pya:synthetic:cmp:25",
                )
                self.assertEqual(pair["verdict"], "insufficient_evidence")
                self.assertEqual(pair["relation"], "not_assessed")
                self.assertIn("unit:unknown", pair["reasons"])

        case_diff = compare(m("a", "100", "110", unit="KB/s"), m("b", "50", "60", unit="kb/s"), "urn:pya:synthetic:cmp:26")
        self.assertEqual(case_diff["verdict"], "incompatible")
        self.assertEqual(case_diff["reasons"], ["unit:differs"])
        self.assertEqual(case_diff["relation"], "not_assessed")

    def test_differing_dataset_still_reported_with_missing_version(self):
        a = m("a", "100", "110")
        b = m("b", "50", "60", dataset_id="urn:pya:synthetic:dataset:two", dataset_version=None)
        result = compare(a, b, "urn:pya:synthetic:cmp:21")
        self.assertEqual(result["verdict"], "incompatible")
        self.assertEqual(result["relation"], "not_assessed")
        self.assertEqual(result["reasons"], ["dataset:differs", "dataset:unknown"])

    def test_absent_benchmark_is_not_a_negative_result(self):
        result = compare(m("a", "100", "110"), absent("b"), "urn:pya:synthetic:cmp:6")
        self.assertEqual(result["verdict"], "insufficient_evidence")
        self.assertIn("measurement:absent", result["reasons"])
        self.assertEqual(result["relation"], "not_assessed")
        self.assertEqual((result["subjects"][1]["low"], result["subjects"][1]["state"]), (None, "unknown"))

    def test_absent_with_differing_conditions_is_not_incompatible(self):
        other = absent("b", metric_id="urn:pya:synthetic:metric:latency", task_id="urn:pya:synthetic:task:two",
                       direction="lower_is_better", evidence_label="vendor_claim")
        for pair in ((m("a", "100", "110"), other), (other, m("a", "100", "110"))):
            result = compare(*pair, "urn:pya:synthetic:cmp:16")
            self.assertEqual(result["verdict"], "insufficient_evidence")
            self.assertIn("measurement:absent", result["reasons"])
            self.assertFalse([r for r in result["reasons"] if r.endswith(":differs")])

    def test_estimate_is_never_ordered(self):
        for first, second in (("estimate", "estimate"), ("estimate", "independent_measurement")):
            result = compare(m("a", "100", "110", evidence_label=first), m("b", "50", "60", evidence_label=second),
                             "urn:pya:synthetic:cmp:17")
            self.assertNotEqual(result["verdict"], "compatible")
            self.assertIn("evidence_label:estimate", result["reasons"])
            self.assertEqual(result["relation"], "not_assessed")
        result = compare(m("a", "100", "110", evidence_label="estimate"), m("b", "50", "60", evidence_label="estimate"),
                         "urn:pya:synthetic:cmp:18")
        self.assertEqual(result["verdict"], "insufficient_evidence")

    def test_withheld_strips_every_derived_field(self):
        ex = "urn:pya:synthetic:config:batch-64"
        result = compare(m("a", "100", "110", display_use="denied", excluded_configurations=[ex]),
                         m("b", "50", "60", review="not_reviewed", hardware_id=None), "urn:pya:synthetic:cmp:19")
        self.assertEqual(result["verdict"], "withheld")
        self.assertEqual(result["reasons"], ["source_use:denied"])
        for subject in result["subjects"]:
            self.assertEqual({k: v for k, v in subject.items() if k != "measurement_id"},
                             {"evidence_label": None, "review": None, "state": None, "low": None, "high": None,
                              "confidence_level": None, "excluded_configurations": None})

    def test_withheld_schema_only_admits_source_use_reasons(self):
        result = compare(m("a", "100", "110", display_use="denied"),
                         m("b", "50", "60", display_use="unknown"), "urn:pya:synthetic:cmp:22")
        self.assertEqual(result["reasons"], ["source_use:denied", "source_use:unknown"])
        result["reasons"].append("hardware:unknown")
        self.assertFalse(Draft202012Validator(_schema()).is_valid(result))

    def test_statistical_conditions(self):
        result = compare(m("a", "100", "110", n_runs=1), m("b", "50", "60"), "urn:pya:synthetic:cmp:7")
        self.assertEqual(result["verdict"], "insufficient_evidence")
        self.assertIn("statistic:insufficient_runs", result["reasons"])
        result = compare(m("a", "100", "110", confidence_level=None), m("b", "50", "60"), "urn:pya:synthetic:cmp:8")
        self.assertIn("statistic:no_confidence_level", result["reasons"])

    def test_confidence_levels_compare_by_exact_value(self):
        a = m("a", "100", "110", confidence_level="0.95")
        b = m("b", "50", "60", confidence_level="0.950")
        result = compare(a, b, "urn:pya:synthetic:cmp:23")
        self.assertEqual((result["verdict"], result["relation"]), ("compatible", "first_better"))
        self.assertEqual([subject["confidence_level"] for subject in result["subjects"]], ["0.95", "0.950"])

    def test_confidence_level_must_be_a_fraction_between_zero_and_one(self):
        for level in ("0", "0.000", "1", "1.0", "101"):
            with (
                self.subTest(level=level),
                self.assertRaisesRegex(ComparabilityError, "^invalid synthetic measurement$"),
            ):
                compare(m("a", "100", "110", confidence_level=level),
                        m("b", "50", "60", confidence_level=level), "urn:pya:synthetic:cmp:24")

    def test_source_use_unknown_or_denied_withholds_values(self):
        for state in ("unknown", "denied"):
            result = compare(m("a", "100", "110", display_use=state), m("b", "50", "60"), "urn:pya:synthetic:cmp:9")
            self.assertEqual(result["verdict"], "withheld")
            self.assertIn("source_use:" + state, result["reasons"])
            self.assertTrue(all(s["low"] is None and s["high"] is None for s in result["subjects"]))
            self.assertEqual(result["relation"], "not_assessed")

    def test_unreviewed_is_not_treated_as_independent(self):
        result = compare(m("a", "100", "110", review="not_reviewed"), m("b", "50", "60"), "urn:pya:synthetic:cmp:10")
        self.assertEqual(result["verdict"], "insufficient_evidence")
        self.assertIn("review:not_independent", result["reasons"])

    def test_contributor_leaderboard_is_kept_separate(self):
        result = compare(m("a", "100", "110", ranking_scope="contributor_leaderboard"), m("b", "50", "60"),
                         "urn:pya:synthetic:cmp:11")
        self.assertEqual(result["verdict"], "incompatible")
        self.assertIn("scope:not_model_benchmark", result["reasons"])

    def test_excluded_configurations_are_carried(self):
        ex = "urn:pya:synthetic:config:batch-64"
        result = compare(m("a", "100", "110", excluded_configurations=[ex]), m("b", "50", "60"), "urn:pya:synthetic:cmp:12")
        self.assertEqual(result["subjects"][0]["excluded_configurations"], [ex])

    def test_bad_input_fails_closed(self):
        good = m("a", "100", "110")
        other = m("b", "50", "60")
        bad = [m("c", "110", "100"), m("c", "1", "2", extra=1), m("c", 1.5, "2"),
               m("c", "1", "2", display_use="maybe"), m("c", "1", "2", state="unknown"),
               m("c", "1", "2", unit=""), m("c", "1", "2", unit="tokens/s\n"),
               m("c", "1", "2", measurement_scope=""), m("c", "1", "2", measurement_scope="end-to-end\n"),
               {k: v for k, v in m("c", "1", "2").items() if k != "unit"},
               {k: v for k, v in m("c", "1", "2").items() if k != "measurement_scope"},
               dict(good, measurement_id="https://example.invalid/x"), "text", None]
        for item in bad:
            with self.assertRaises(ComparabilityError):
                compare(good, item, "urn:pya:synthetic:cmp:13")
        with self.assertRaises(ComparabilityError):
            compare(good, copy.deepcopy(good), "urn:pya:synthetic:cmp:14")
        with self.assertRaises(ComparabilityError):
            compare(good, other, "bad id")

    def test_conflicting_reasons_all_reported(self):
        result = compare(m("a", "100", "110"), m("b", "50", "60", precision="int8", hardware_id=None),
                         "urn:pya:synthetic:cmp:15")
        self.assertEqual(result["verdict"], "incompatible")
        self.assertEqual(result["reasons"], ["hardware:unknown", "precision:differs"])


class RankSetTests(unittest.TestCase):
    def test_strict_order_when_all_separated(self):
        out = rank_set([m("a", "50", "60"), m("b", "100", "110"), m("c", "200", "210")], "urn:pya:synthetic:set1")
        self.assertEqual(out["ordering"], "strict")
        self.assertEqual([x.rsplit(":", 1)[1] for x in out["ranked"]], ["c", "b", "a"])

    def test_tie_keeps_partial_order_without_list(self):
        out = rank_set([m("a", "50", "60"), m("b", "55", "65"), m("c", "200", "210")], "urn:pya:synthetic:set2")
        self.assertEqual((out["ordering"], out["ranked"]), ("partial", None))

    def test_one_incomparable_member_withholds_the_order(self):
        out = rank_set([m("a", "50", "60"), m("b", "100", "110"), m("c", "200", "210", hardware_id="urn:pya:synthetic:hardware:two")], "urn:pya:synthetic:set3")
        self.assertEqual((out["ordering"], out["ranked"]), ("withheld", None))

    def test_absent_member_withholds_the_order(self):
        out = rank_set([m("a", "50", "60"), absent("b")], "urn:pya:synthetic:set4")
        self.assertEqual((out["ordering"], out["ranked"]), ("withheld", None))

    def test_unit_or_measurement_scope_mismatch_or_unknown_withholds_set(self):
        for override in (
            {"unit": "requests/s"},
            {"unit": None},
            {"unit": "unknown"},
            {"unit": "Unknown"},
            {"unit": "UNKNOWN"},
            {"measurement_scope": "decode-only"},
            {"measurement_scope": None},
            {"measurement_scope": "unknown"},
        ):
            with self.subTest(override=override):
                out = rank_set([m("a", "50", "60"), m("b", "100", "110", **override)], "urn:pya:synthetic:set6")
                self.assertEqual((out["ordering"], out["ranked"]), ("withheld", None))
        for first_unit, second_unit in (("Unknown", "Unknown"), ("Unknown", "UNKNOWN")):
            with self.subTest(first_unit=first_unit, second_unit=second_unit):
                out = rank_set(
                    [m("a", "50", "60", unit=first_unit), m("b", "100", "110", unit=second_unit)],
                    "urn:pya:synthetic:set7",
                )
                self.assertEqual((out["ordering"], out["ranked"]), ("withheld", None))

    def test_bad_set_sizes(self):
        for bad in ([], [m("a", "1", "2")], "x"):
            with self.assertRaises(ComparabilityError):
                rank_set(bad, "urn:pya:synthetic:set5")


if __name__ == "__main__":
    unittest.main()
