"""Synthetic conflict and anomaly tests. Nothing here decides a correct value."""
from decimal import Context, localcontext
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

    def test_numeric_normalization_ignores_trailing_zeros_and_keeps_original_strings(self):
        self.assertEqual(group_conflicts([claim(1, value="1.0"), claim(2, value="1.00")])["conflicts"], [])
        out = group_conflicts([claim(1, value="1.0"), claim(2, value="1.00"), claim(3, value="2.00")])
        self.assertEqual(len(out["conflicts"]), 1)
        conflict = out["conflicts"][0]
        self.assertEqual(conflict["distinct_answers"], 2)
        self.assertEqual([c["value"] for c in conflict["candidates"]], ["1.0", "1.00", "2.00"])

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

    def test_impossible_observation_times_are_rejected(self):
        for value in ("2026-25-12T00:00:00Z", "2026-02-30T00:00:00Z", "2026-02-29T00:00:00Z",
                      "2026-11-01T24:00:00Z", "2026-11-01T00:60:00Z", "2026-11-01T00:00:60Z"):
            with self.subTest(observed_at=value), self.assertRaisesRegex(
                    AnomalyError, r"^observed_at must be a UTC instant$"):
                group_conflicts([{**claim(1), "observed_at": value}])
        leap_day = {**claim(2, value="2.00"), "observed_at": "2028-02-29T23:59:59Z"}
        self.assertIn(leap_day, group_conflicts([claim(1), leap_day])["conflicts"][0]["candidates"])


class DetectTests(unittest.TestCase):
    def kinds(self, prev, cur, th=TH):
        return [(f["kind"], f["threshold_status"]) for f in detect(prev, cur, th)]

    def test_price_jump_uses_configured_ratio_both_directions(self):
        self.assertEqual(self.kinds([claim(1, value="1.00")], [claim(2, value="1.40")]), [])
        self.assertEqual(self.kinds([claim(1, value="1.00")], [claim(2, value="3.00")]), [("price_jump", "configured")])
        self.assertEqual(self.kinds([claim(1, value="3.00")], [claim(2, value="1.00")]), [("price_jump", "configured")])

    def test_exact_decimal_normalization_and_precision_independent_ratios(self):
        self.assertEqual(self.kinds([claim(1, value="1.0")], [claim(2, value="1.00")]), [])
        self.assertEqual(self.kinds([claim(1, value="0")], [claim(2, value="0.00")]), [])
        self.assertEqual(
            self.kinds(
                [claim(1, field="measurement", unit="tok", currency=None, value="5.0")],
                [claim(2, field="measurement", unit="tok", currency=None, value="5.000")],
            ),
            [],
        )
        above = "2.000000000000000000000000000001"
        for prec in (5, 28, 80):
            with self.subTest(prec=prec), localcontext(Context(prec=prec)):
                self.assertEqual(
                    self.kinds([claim(1, value="1")], [claim(2, value=above)]),
                    [("price_jump", "configured")],
                )
                self.assertEqual(
                    self.kinds([claim(1, value=above)], [claim(2, value="1")]),
                    [("price_jump", "configured")],
                )
                self.assertEqual(
                    self.kinds([claim(1, value="1.0000000000000001")], [claim(2, value="2.0000000000000001")]),
                    [],
                )

    def test_non_positive_prices_flag_price_jump(self):
        for prev_val, cur_val in (("1", "-3"), ("-3", "1"), ("0", "1"), ("1", "0"), ("-1", "-3")):
            with self.subTest(prev=prev_val, cur=cur_val):
                self.assertEqual(
                    self.kinds([claim(1, value=prev_val)], [claim(2, value=cur_val)]),
                    [("price_jump", "configured")],
                )

    def test_duplicate_same_source_key_is_order_independent(self):
        a = claim(2, value="1.00")
        b = claim(3, value="3.00")
        first = detect([claim(1, value="1.00")], [a, b], TH)
        second = detect([claim(1, value="1.00")], [b, a], TH)
        self.assertEqual(first, second)
        self.assertEqual([(f["kind"], f["claim_id"], f["threshold_status"]) for f in first],
                         [("ambiguous_claim", a["claim_id"], "not_needed")])
        self.assertEqual(detect([], [a, b], TH), detect([], [b, a], TH))
        self.assertEqual(
            [(f["kind"], f["threshold_status"]) for f in detect([a, b], [], TH)],
            [("ambiguous_claim", "not_needed"), ("disappeared", "not_needed")],
        )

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
        self.assertEqual(
            self.kinds([claim(1, value="unknown", currency="USD")], [claim(2, value="unknown", currency="EUR")]),
            [("meter_or_currency_changed", "not_needed")],
        )
        self.assertEqual(
            self.kinds([claim(1, value="unknown", unit="usd-per-hour")], [claim(2, value="unknown", unit="usd-per-1m")]),
            [("meter_or_currency_changed", "not_needed")],
        )

    def test_implausible_measurement(self):
        m = lambda n, v: claim(n, field="measurement", unit="tok", currency=None, value=v)
        self.assertEqual(self.kinds([], [m(1, "4096")]), [])
        self.assertEqual(self.kinds([], [m(1, "99999999")]), [("implausible_measurement", "configured")])
        self.assertEqual(self.kinds([], [m(1, "unknown")]), [])

    def test_measurement_unit_change_and_unknown_transitions_are_flagged(self):
        m = lambda n, v, unit="GB": claim(n, field="measurement", unit=unit, currency=None, value=v)
        for th in (TH, {}):
            with self.subTest(thresholds=bool(th)):
                k = lambda prev, cur: [x for x, _ in self.kinds([prev], [cur], th)]
                self.assertIn("measurement_unit_changed", k(m(1, "5"), m(2, "5", unit="MB")))
                self.assertIn("measurement_unit_changed", k(m(1, "5"), m(2, "5000", unit="MB")))
                self.assertIn("measurement_became_or_left_unknown", k(m(1, "5"), m(2, "unknown")))
                self.assertIn("measurement_became_or_left_unknown", k(m(1, "unknown"), m(2, "5")))

    def test_bad_threshold_config(self):
        for bad in ({"x|price": {"max_ratio": 2}}, {"x|price": {"bogus": "1"}}, {"x|price": []},
                    {"x|price": {"max_ratio": "-1"}}, {"x|price": {"max_ratio": "0"}},
                    {"x|price": {"max_ratio": "0.5"}},
                    {"x|measurement": {"min": "10", "max": "5"}}):
            key, val = next(iter(bad.items()))
            field = key.split("|", 1)[1]
            with self.subTest(bad=bad), self.assertRaises(AnomalyError):
                detect([claim(1)], [claim(2, value="2.00")], {f"{SRC}|{field}": val})
        with self.assertRaises(AnomalyError):
            detect([], [], {f"{SRC}|price": {"max_ratio": "-1"}})

    def test_flags_never_carry_a_replacement_value(self):
        for f in detect([claim(1)], [claim(2, value="9.00")], TH):
            self.assertEqual(f["action"], "route_to_review")
            self.assertFalse({"value", "corrected_value", "winner"} & set(f))


class EvaluationTests(unittest.TestCase):
    def test_counts_missed_and_noisy(self):
        histories = [
            {"name": "big-jump", "previous": [claim(1)], "current": [claim(2, value="5.00")], "material": True},
            {"name": "small-change", "previous": [claim(1)], "current": [claim(2, value="1.10")], "material": False},
            {"name": "in-range-measurement-shift",
             "previous": [claim(1, field="measurement", unit="tok", currency=None, value="5")],
             "current": [claim(2, field="measurement", unit="tok", currency=None, value="900")],
             "material": True},
            {"name": "noisy-removal", "previous": [claim(1)], "current": [], "material": False},
        ]
        result = evaluate(histories, TH)
        self.assertEqual((result["true_alerts"], result["missed"], result["noisy"], result["correctly_quiet"]), (1, 1, 1, 1))
        self.assertEqual(result["missed_names"], ["in-range-measurement-shift"])
        self.assertEqual(result["noisy_names"], ["noisy-removal"])

    def test_missing_thresholds_are_reported_not_hidden(self):
        other = "urn:pya:synthetic:source:unconfigured"
        result = evaluate([{"name": "x", "previous": [claim(1, source=other)],
                            "current": [claim(2, value="9.00", source=other)], "material": True}], TH)
        self.assertEqual((result["true_alerts"], result["missing_threshold_reviews"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
