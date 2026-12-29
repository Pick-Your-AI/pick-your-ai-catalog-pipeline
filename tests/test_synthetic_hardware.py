"""Offline synthetic hardware manual-intake and comparison boundaries."""
from copy import deepcopy
from dataclasses import dataclass
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.synthetic_hardware import HardwareIntakeError, manual_intake, compare_observations


@dataclass(frozen=True)
class Decision:
    allowed: bool


def submission(sources=None, **kwargs):
    return {
        "synthetic": True,
        "intended_use": "internal_research",
        "checked_at": "2026-12-29",
        "sources": sources if sources is not None else [{
            "source_id": "urn:pya:synthetic:source:fictional-maker",
            "observed_at": "2026-12-01",
            "values": {
                "memory_capacity": {"value": 24, "unit": "GB"},
                "memory_transfer_rate": {"value": 28000, "unit": "MT/s"},
            },
        }],
        **kwargs,
    }


def allow(_request):
    return Decision(True)


class SyntheticHardwareTests(unittest.TestCase):
    def test_units_and_original_source_dates_are_preserved(self):
        result = manual_intake(submission(), allow)
        claims = result["claims"]
        by_field = {claim["field"]: claim for claim in claims}
        self.assertEqual((by_field["memory_capacity"]["value"],
                          by_field["memory_capacity"]["unit"]), (24, "GB"))
        self.assertEqual((by_field["memory_transfer_rate"]["value"],
                          by_field["memory_transfer_rate"]["unit"]), (28000, "MT/s"))
        for claim in claims:
            self.assertEqual(claim["source_id"], "urn:pya:synthetic:source:fictional-maker")
            self.assertEqual(claim["observed_at"], "2026-12-01")
        self.assertFalse(result["publication_eligible"])

    def test_mhz_remains_distinct_from_mt_per_second(self):
        rows = submission()["sources"]
        rows[0]["values"]["memory_transfer_rate"]["unit"] = "MHz"
        result = manual_intake(submission(rows), allow)
        claim = next(c for c in result["claims"] if c["field"] == "memory_transfer_rate")
        self.assertEqual((claim["value"], claim["unit"]), (28000, "MHz"))

    def test_conflicting_source_claims_are_retained_for_review(self):
        rows = submission()["sources"] + [{
            "source_id": "urn:pya:synthetic:source:fictional-reviewer",
            "observed_at": "2026-12-03",
            "values": {"memory_transfer_rate": {"value": 32000, "unit": "MT/s"}},
        }]
        result = manual_intake(submission(rows), allow)
        rates = [c for c in result["claims"] if c["field"] == "memory_transfer_rate"]
        self.assertEqual(len(rates), 2)
        self.assertEqual({c["source_id"] for c in rates}, {
            "urn:pya:synthetic:source:fictional-maker",
            "urn:pya:synthetic:source:fictional-reviewer"})
        self.assertTrue(all(c["conflict"] and c["review_required"] for c in rates))

    def test_missing_and_invalid_values_remain_unknown(self):
        rows = [{
            "source_id": "urn:pya:synthetic:source:fictional-maker",
            "observed_at": "2026-12-01",
            "values": {"memory_transfer_rate": {"value": 28000, "unit": "watts"}},
        }]
        result = manual_intake(submission(rows), allow)
        unknown = [c for c in result["claims"] if c["status"] == "unknown"]
        self.assertEqual({c["field"] for c in unknown},
                         {"memory_capacity", "memory_transfer_rate"})
        self.assertTrue(all(c["value"] is None and c["unit"] is None for c in unknown))

    def test_denied_permission_fails_closed_with_no_partial_output(self):
        calls = []
        decisions = []

        def decide(request):
            calls.append(request)
            allowed = request["field"] != "memory_transfer_rate"
            decisions.append(allowed)
            return Decision(allowed)

        with self.assertRaises(HardwareIntakeError):
            manual_intake(submission(), decide)
        self.assertEqual([c["field"] for c in calls], ["memory_capacity", "memory_transfer_rate"])
        self.assertEqual(decisions, [True, False])

    def test_permission_is_required_for_absent_unknown_fields(self):
        calls = []

        def decide(request):
            calls.append(request)
            return Decision(request["field"] != "memory_capacity")

        sparse = submission([{
            "source_id": "urn:pya:synthetic:source:fictional-maker",
            "observed_at": "2026-12-01",
            "values": {"memory_transfer_rate": {"value": 28000, "unit": "MT/s"}},
        }])
        with self.assertRaises(HardwareIntakeError):
            manual_intake(sparse, decide)
        self.assertIn("memory_capacity", {call["field"] for call in calls})

    def test_missing_permission_callback_fails_closed(self):
        with self.assertRaises(HardwareIntakeError):
            manual_intake(submission(), None)

    def test_permission_decision_exception_fails_closed(self):
        def broken(_request):
            raise RuntimeError("fixture failure")

        with self.assertRaises(HardwareIntakeError):
            manual_intake(submission(), broken)

    def test_unchanged_comparison_records_only_check_date(self):
        current = manual_intake(submission(), allow)
        result = compare_observations(current, deepcopy(current), "2026-12-30")
        self.assertEqual(result, {"status": "unchanged", "checked_at": "2026-12-30",
                                  "publication_eligible": False})

    def test_changed_comparison_is_review_proposal_and_does_not_mutate_approved_data(self):
        previous = manual_intake(submission(), allow)
        before = deepcopy(previous)
        changed = deepcopy(previous)
        changed["claims"][0]["value"] = 32
        result = compare_observations(previous, changed, "2026-12-30")
        self.assertEqual(result["status"], "review_proposal")
        self.assertFalse(result["publication_eligible"])
        self.assertEqual(previous, before)
        self.assertEqual(result["approved_observation_unchanged"], before)
        self.assertEqual(result["proposed_observation"]["claims"][0]["value"], 32)


if __name__ == "__main__":
    unittest.main(verbosity=2)
