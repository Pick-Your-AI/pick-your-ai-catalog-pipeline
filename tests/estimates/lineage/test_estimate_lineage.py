"""Tests for the synthetic CP-09.03 estimate lineage draft."""
import copy
import hashlib
import json
import unittest

from src.estimates.lineage import (
    EstimateError, FORMULA_ID, FORMULA_VERSION, derive_estimate,
    differs_from_current, verify_estimate)

_ROLES = {
    "compute_rate": ("rate", "currency_per_hour"),
    "utilization": ("utilization", "fraction"),
    "power_draw": ("power_measurement", "kilowatt"),
    "energy_price": ("rate", "currency_per_kilowatt_hour"),
    "amortization": ("amortization", "currency_per_hour"),
    "labor": ("labor_assumption", "currency_per_hour"),
}


def measured(role, value, version=1):
    kind, unit = _ROLES[role]
    return {"role": role, "kind": kind, "state": "measured", "unit": unit,
            "fact_ref": "urn:pya:synthetic:fact:" + role, "fact_version": version,
            "value": value, "low": None, "high": None, "basis": None, "reason": None}


def assumed(role, low, high):
    kind, unit = _ROLES[role]
    return {"role": role, "kind": kind, "state": "assumed", "unit": unit,
            "fact_ref": None, "fact_version": None, "value": None, "low": low,
            "high": high, "basis": "Synthetic planning assumption", "reason": None}


def unknown(role):
    kind, unit = _ROLES[role]
    return {"role": role, "kind": kind, "state": "unknown", "unit": unit,
            "fact_ref": None, "fact_version": None, "value": None, "low": None,
            "high": None, "basis": None, "reason": "No accepted source input yet"}


def request(inputs=None, excluded=("labor",)):
    return {
        "estimate_id": "urn:pya:synthetic:estimate:one",
        "formula": {"formula_id": FORMULA_ID, "version": FORMULA_VERSION},
        "scenario": {"region": "eu-west", "workload": "urn:pya:synthetic:workload:one",
                     "currency": "USD", "horizon_hours": "100",
                     "excluded_components": list(excluded)},
        "inputs": inputs or [
            measured("compute_rate", "2.5"), assumed("utilization", "0.4", "0.8"),
            measured("power_draw", "0.7"), measured("energy_price", "0.15"),
            measured("amortization", "0.3"), unknown("labor")],
    }


class DeriveTests(unittest.TestCase):
    def test_interval_with_qualifiers_and_no_point(self):
        estimate = derive_estimate(request())
        self.assertEqual(estimate["result"]["state"], "bounded")
        self.assertEqual((estimate["result"]["low"], estimate["result"]["high"]), ("284.2", "288.4"))
        self.assertEqual(estimate["result"]["qualifiers"],
                         ["assumed_inputs", "excluded_components", "range_not_point"])
        self.assertNotIn("point", estimate["result"])
        self.assertIs(estimate["ranking_eligible"], False)
        self.assertIs(estimate["publication_eligible"], False)
        self.assertTrue(verify_estimate(estimate))

    def test_unknown_input_withholds_component_and_total(self):
        estimate = derive_estimate(request(excluded=()))
        result = estimate["result"]
        self.assertEqual(result["state"], "withheld")
        self.assertEqual((result["low"], result["high"]), (None, None))
        self.assertEqual(result["withheld_reasons"], ["missing_labor"])
        labor = [c for c in estimate["components"] if c["component"] == "labor"][0]
        self.assertEqual(labor["status"], "missing")
        self.assertNotEqual(labor["low"], "0")

    def test_unmeasured_power_is_never_zero(self):
        inputs = request()["inputs"]
        inputs[2] = unknown("power_draw")
        estimate = derive_estimate(request(inputs))
        self.assertEqual(estimate["result"]["withheld_reasons"], ["missing_energy"])
        self.assertIsNone(estimate["result"]["low"])

    def test_excluded_component_is_listed_not_zero(self):
        estimate = derive_estimate(request())
        labor = [c for c in estimate["components"] if c["component"] == "labor"][0]
        self.assertEqual((labor["status"], labor["low"], labor["high"]), ("excluded", None, None))

    def test_all_components_excluded_is_withheld(self):
        estimate = derive_estimate(request(excluded=("compute", "energy", "amortization", "labor")))
        self.assertEqual(estimate["result"]["withheld_reasons"], ["no_component_in_scope"])

    def test_rounding_widens_outward(self):
        inputs = request()["inputs"]
        inputs[0] = measured("compute_rate", "0.000000000001")
        inputs[1] = assumed("utilization", "0.5", "0.5")
        inputs[3] = measured("energy_price", "0.000000000001")
        inputs[2] = measured("power_draw", "0.000000000001")
        inputs[4] = measured("amortization", "0")
        estimate = derive_estimate(request(inputs, excluded=("labor",)))
        energy = [c for c in estimate["components"] if c["component"] == "energy"][0]
        self.assertEqual((energy["low"], energy["high"]), ("0", "0.000000000001"))

    def test_rounding_widens_outward_on_the_low_side(self):
        # 0.1234567890129 rounds to nearest as ...9013, so the outward floor
        # ...9012 proves the low side rounds down, not to nearest.
        spec = request(excluded=("energy", "amortization", "labor"))
        spec["scenario"]["horizon_hours"] = "1"
        spec["inputs"][0] = measured("compute_rate", "0.1234567890129")
        estimate = derive_estimate(spec)
        compute = [c for c in estimate["components"] if c["component"] == "compute"][0]
        self.assertEqual((compute["low"], compute["high"]),
                         ("0.123456789012", "0.123456789013"))

    def test_bad_requests_fail_closed(self):
        cases = []
        bad = request(); bad["formula"]["version"] = "9.9.9"; cases.append(bad)
        bad = request(); bad["inputs"].pop(); cases.append(bad)
        bad = request(); bad["inputs"][0]["unit"] = "fraction"; cases.append(bad)
        bad = request(); bad["inputs"].append(copy.deepcopy(bad["inputs"][0])); cases.append(bad)
        bad = request(); bad["inputs"][1] = assumed("utilization", "0.5", "1.5"); cases.append(bad)
        bad = request(); bad["inputs"][1] = assumed("utilization", "0.9", "0.5"); cases.append(bad)
        bad = request(); bad["inputs"][0]["value"] = 2.5; cases.append(bad)
        bad = request(); bad["scenario"]["horizon_hours"] = "0"; cases.append(bad)
        bad = request(); bad["scenario"]["currency"] = "usd"; cases.append(bad)
        bad = request(); bad["extra"] = 1; cases.append(bad)
        bad = request(); bad["inputs"][0]["fact_ref"] = "https://example.invalid/x"; cases.append(bad)
        bad = request(); bad["inputs"][0]["state"] = "measured"; bad["inputs"][0]["value"] = None; cases.append(bad)
        bad = request(excluded=("labor", "energy")); bad["inputs"][1] = assumed("utilization", "0.9", "0.5"); cases.append(bad)
        bad = request(excluded=("labor", "energy")); bad["inputs"][1] = assumed("utilization", "0.5", "1.5"); cases.append(bad)
        bad = request(excluded=("labor", "energy")); bad["inputs"][1] = measured("utilization", "1.5"); cases.append(bad)
        bad = request(excluded=("labor",)); bad["inputs"][2] = unknown("power_draw"); bad["inputs"][1] = assumed("utilization", "0.5", "1.5"); cases.append(bad)
        bad = request(excluded=("labor",)); bad["inputs"][2] = unknown("power_draw"); bad["inputs"][1] = assumed("utilization", "0.9", "0.5"); cases.append(bad)
        bad = request(excluded=("labor",)); bad["inputs"][-1] = assumed("labor", "5", "2"); cases.append(bad)
        for case in cases:
            with self.assertRaises(EstimateError):
                derive_estimate(case)

    def test_assumed_range_is_not_marked_measured(self):
        estimate = derive_estimate(request())
        util = [i for i in estimate["inputs"] if i["role"] == "utilization"][0]
        self.assertEqual(util["state"], "assumed")
        self.assertIsNone(util["value"])

    def test_out_of_range_component_withholds_total(self):
        spec = request()
        spec["scenario"]["horizon_hours"] = "10"
        spec["inputs"][0] = measured("compute_rate", "100000000000000000")
        estimate = derive_estimate(spec)
        self.assertEqual(estimate["components"][0],
                         {"component": "compute", "status": "out_of_range",
                          "low": None, "high": None})
        self.assertEqual(estimate["result"]["withheld_reasons"], ["out_of_range_compute"])
        self.assertTrue(verify_estimate(estimate))

    def test_maximum_precision_energy_records_out_of_range(self):
        largest = "999999999999999999.999999999999999999"
        spec = request(excluded=("compute", "amortization", "labor"))
        spec["scenario"]["horizon_hours"] = largest
        spec["inputs"][1] = measured("utilization", "0.999999999999999999")
        spec["inputs"][2] = measured("power_draw", largest)
        spec["inputs"][3] = measured("energy_price", largest)
        estimate = derive_estimate(spec)
        self.assertEqual(estimate["components"][1],
                         {"component": "energy", "status": "out_of_range",
                          "low": None, "high": None})
        self.assertEqual(estimate["result"]["withheld_reasons"], ["out_of_range_energy"])
        self.assertTrue(verify_estimate(estimate))

    def test_total_out_of_range_when_components_sum_past_limit(self):
        # Each component is below 1e18, but the total reaches it, so the
        # result is withheld as out of range.
        spec = request(excluded=("energy", "labor"))
        spec["scenario"]["horizon_hours"] = "1"
        spec["inputs"][0] = measured("compute_rate", "600000000000000000")
        spec["inputs"][4] = measured("amortization", "600000000000000000")
        estimate = derive_estimate(spec)
        self.assertEqual(estimate["result"]["state"], "withheld")
        self.assertEqual(estimate["result"]["withheld_reasons"], ["result_out_of_range"])
        self.assertTrue(verify_estimate(estimate))

    def test_labor_cannot_be_recorded_as_measured(self):
        spec = request(excluded=())
        spec["inputs"][-1] = measured("labor", "2")
        with self.assertRaises(EstimateError):
            derive_estimate(spec)


class LineageTests(unittest.TestCase):
    def test_tampered_result_or_input_fails_verification(self):
        estimate = derive_estimate(request())
        forged = copy.deepcopy(estimate)
        forged["result"]["low"] = "1"
        self.assertFalse(verify_estimate(forged))
        forged = copy.deepcopy(estimate)
        forged["inputs"][0]["value"] = "0.1"
        self.assertFalse(verify_estimate(forged))
        forged = copy.deepcopy(estimate)
        forged["ranking_eligible"] = True
        self.assertFalse(verify_estimate(forged))

    def test_newer_price_does_not_rewrite_pinned_estimate(self):
        pinned = derive_estimate(request())
        snapshot = copy.deepcopy(pinned)
        newer = request()["inputs"]
        newer[0] = measured("compute_rate", "3.0", version=2)
        self.assertTrue(differs_from_current(pinned, newer))
        self.assertEqual(pinned, snapshot)
        self.assertTrue(verify_estimate(pinned))
        replacement = request(newer)
        replacement["estimate_id"] = "urn:pya:synthetic:estimate:two"
        second = derive_estimate(replacement)
        self.assertNotEqual(second["inputs_sha256"], pinned["inputs_sha256"])
        self.assertEqual(pinned, snapshot)

    def test_same_inputs_are_not_reported_as_different(self):
        pinned = derive_estimate(request())
        self.assertFalse(differs_from_current(pinned, request()["inputs"]))

    def test_input_versions_are_part_of_lineage(self):
        other = request()
        other["inputs"][0] = measured("compute_rate", "2.5", version=2)
        self.assertNotEqual(derive_estimate(request())["inputs_sha256"],
                            derive_estimate(other)["inputs_sha256"])

    def test_role_and_exclusion_order_do_not_change_lineage(self):
        spec = request(excluded=("amortization", "labor"))
        pinned = derive_estimate(spec)
        spec["inputs"].reverse()
        spec["scenario"]["excluded_components"].reverse()
        self.assertEqual(pinned, derive_estimate(spec))
        self.assertFalse(differs_from_current(pinned, spec["inputs"]))

    def test_reusing_request_cannot_mutate_a_pinned_receipt(self):
        spec = request()
        pinned = derive_estimate(spec)
        snapshot = copy.deepcopy(pinned)
        spec["inputs"][0].update(value="3", fact_version=2)
        self.assertTrue(differs_from_current(pinned, spec["inputs"]))
        spec["formula"]["version"] = "9.9.9"
        spec["scenario"]["excluded_components"].append("compute")
        self.assertEqual(snapshot, pinned)
        self.assertTrue(verify_estimate(pinned))

    def test_verify_preserves_earlier_draft_order(self):
        receipt = derive_estimate(request(excluded=("amortization", "labor")))
        receipt["inputs"].reverse()
        receipt["scenario"]["excluded_components"].reverse()
        self.assertFalse(verify_estimate(receipt))
        payload = {key: receipt[key] for key in ("formula", "scenario", "inputs")}
        stored = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                            ensure_ascii=False).encode("utf-8")
        receipt["inputs_sha256"] = hashlib.sha256(stored).hexdigest()
        self.assertTrue(verify_estimate(receipt))
        self.assertFalse(differs_from_current(receipt, request()["inputs"]))


if __name__ == "__main__":
    unittest.main()
