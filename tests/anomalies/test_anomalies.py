"""Synthetic conflict and anomaly tests. Nothing here decides a correct value."""
import copy
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator

from src.validation.anomalies import AnomalyError, detect, evaluate, group_conflicts

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "schemas/conflict.schema.json").read_text())
SRC = "urn:pya:synthetic:source:a"
SUBJECT = "urn:pya:synthetic:offering:one"
TH = json.loads((Path(__file__).parent / "thresholds.json").read_text())["thresholds"]


def claim(n, field="price", value="1.00", scope=None, source=SRC, unit="usd-per-hour", currency="USD", subject=SUBJECT):
    return {"claim_id": f"urn:pya:synthetic:claim:{n}", "subject_id": subject, "field": field,
            "scope": scope or {"region": "synthetic-east"}, "value": value, "unit": unit,
            "currency": currency, "source_id": source, "evidence_ref": f"urn:pya:synthetic:evidence:{n}",
            "observed_at": "2026-11-01T00:00:00Z"}


class ConflictTests(unittest.TestCase):
    def test_majority_never_resolves(self):
        claims = [claim(1, value="1.00"), claim(2, value="1.00", source="urn:pya:synthetic:source:b"),
                  claim(3, value="1.00", source="urn:pya:synthetic:source:c"), claim(4, value="9.00")]
        out = group_conflicts(claims)
        self.assertEqual(len(out["conflicts"]), 1)
        conflict = out["conflicts"][0]
        self.assertEqual(len(conflict["candidates"]), 4)
        self.assertIsNone(conflict["resolution"])
        self.assertEqual(conflict["status"], "unadjudicated")
        self.assertEqual(conflict["selection_method"], "none")
        self.assertEqual(list(Draft202012Validator(SCHEMA).iter_errors(conflict)), [])

    def test_unknown_stays_a_candidate_not_outvoted(self):
        claims = [claim(1, field="capability", unit=None, currency=None, value="yes"),
                  claim(2, field="capability", unit=None, currency=None, value="yes"),
                  claim(3, field="capability", unit=None, currency=None, value="unknown")]
        conflict = group_conflicts(claims)["conflicts"][0]
        self.assertEqual({c["value"] for c in conflict["candidates"]}, {"yes", "unknown"})
        self.assertEqual(conflict["route"], "claim_conflict_authority")

    def test_candidate_claims_are_preserved_exactly(self):
        claims = [claim(1), claim(2, value="2.00")]
        before = copy.deepcopy(claims)
        out = group_conflicts(claims)
        self.assertEqual(claims, before)
        self.assertEqual(sorted(out["conflicts"][0]["candidates"], key=lambda c: c["claim_id"]), before)

    def test_regional_variation_is_not_a_conflict(self):
        out = group_conflicts([claim(1), claim(2, value="2.00", scope={"region": "synthetic-west"})])
        self.assertEqual(out["conflicts"], [])
        self.assertEqual(len(out["variations"]), 1)

    def test_currency_difference_is_a_conflict_and_license_routes_to_rights(self):
        out = group_conflicts([claim(1), claim(2, currency="EUR"),
                               claim(3, field="license", unit=None, currency=None, value="terms-a"),
                               claim(4, field="license", unit=None, currency=None, value="terms-b")])
        self.assertEqual({c["field"]: c["route"] for c in out["conflicts"]},
                         {"price": "price_semantics_authority", "license": "source_rights_authority"})

    def test_hostile_input_rejected_without_echo(self):
        bad = [claim(1, value="1e3"), claim(1, value="1,5"), claim(1, source="urn:pya:real:source:x"),
               {**claim(1), "extra": "x"}, claim(1, field="color"), claim(1, scope={"k": "v\n"})]
        for item in bad:
            with self.subTest(item=item), self.assertRaises(AnomalyError):
                group_conflicts([item])
        with self.assertRaises(AnomalyError):
            group_conflicts([claim(1), claim(1)])
        try:
            group_conflicts([{**claim(1), "SECRETKEY": "SECRETVALUE"}])
        except AnomalyError as error:
            self.assertNotIn("SECRET", str(error))


class DetectTests(unittest.TestCase):
    def kinds(self, prev, cur, th=TH):
        return [(f["kind"], f["threshold_status"]) for f in detect(prev, cur, th)]

    def test_price_jump_uses_configured_ratio_both_directions(self):
        self.assertEqual(self.kinds([claim(1, value="1.00")], [claim(2, value="1.40")]), [])
        self.assertEqual(self.kinds([claim(1, value="1.00")], [claim(2, value="3.00")]), [("price_jump", "configured")])
        self.assertEqual(self.kinds([claim(1, value="3.00")], [claim(2, value="1.00")]), [("price_jump", "configured")])

    def test_missing_threshold_is_unknown_and_still_routes(self):
        other = "urn:pya:synthetic:source:unconfigured"
        got = self.kinds([claim(1, source=other)], [claim(2, value="1.01", source=other)])
        self.assertEqual(got, [("price_changed", "missing")])
        self.assertEqual(self.kinds([], [claim(3, field="measurement", unit="tok", currency=None, source=other)]),
                         [("measurement_unchecked", "missing")])

    def test_always_flagged_changes(self):
        lic = lambda n, v: claim(n, field="license", unit=None, currency=None, value=v)
        self.assertEqual(self.kinds([lic(1, "a")], [lic(2, "b")]), [("license_changed", "not_needed")])
        self.assertEqual(self.kinds([claim(1)], []), [("disappeared", "not_needed")])
        self.assertEqual(self.kinds([claim(1)], [claim(2, currency="EUR")]), [("meter_or_currency_changed", "not_needed")])
        self.assertEqual(self.kinds([claim(1)], [claim(2, value="unknown")]), [("price_became_or_left_unknown", "not_needed")])

    def test_implausible_measurement(self):
        m = lambda n, v: claim(n, field="measurement", unit="tok", currency=None, value=v)
        self.assertEqual(self.kinds([], [m(1, "4096")]), [])
        self.assertEqual(self.kinds([], [m(1, "99999999")]), [("implausible_measurement", "configured")])
        self.assertEqual(self.kinds([], [m(1, "unknown")]), [])

    def test_bad_threshold_config(self):
        for bad in ({"x|price": {"max_ratio": 2}}, {"x|price": {"bogus": "1"}}, {"x|price": []}):
            with self.assertRaises(AnomalyError):
                detect([claim(1)], [claim(2, value="2.00")], {f"{SRC}|price": list(bad.values())[0]})

    def test_flags_never_carry_a_replacement_value(self):
        for f in detect([claim(1)], [claim(2, value="9.00")], TH):
            self.assertEqual(f["action"], "route_to_review")
            self.assertFalse({"value", "corrected_value", "winner"} & set(f))


class EvaluationTests(unittest.TestCase):
    def test_counts_missed_and_noisy(self):
        histories = [
            {"name": "big-jump", "previous": [claim(1)], "current": [claim(2, value="5.00")], "material": True},
            {"name": "small-change", "previous": [claim(1)], "current": [claim(2, value="1.10")], "material": False},
            {"name": "license-change-quiet?", "previous": [], "current": [], "material": True},
            {"name": "noisy-removal", "previous": [claim(1)], "current": [], "material": False},
        ]
        result = evaluate(histories, TH)
        self.assertEqual((result["true_alerts"], result["missed"], result["noisy"], result["correctly_quiet"]), (1, 1, 1, 1))
        self.assertEqual(result["missed_names"], ["license-change-quiet?"])
        self.assertEqual(result["noisy_names"], ["noisy-removal"])

    def test_missing_thresholds_are_reported_not_hidden(self):
        other = "urn:pya:synthetic:source:unconfigured"
        result = evaluate([{"name": "x", "previous": [claim(1, source=other)],
                            "current": [claim(2, value="9.00", source=other)], "material": True}], TH)
        self.assertEqual((result["true_alerts"], result["missing_threshold_reviews"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
