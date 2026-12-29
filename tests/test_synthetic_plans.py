"""Local synthetic manual plan intake checks."""
import copy
import unittest

from src.synthetic_plans import SyntheticPlanError, intake_plan


USE = "internal_review"


def observation(region="north", price="9.00", effective="2026-01-01"):
    return {
        "synthetic": True,
        "plan_id": "urn:pya:synthetic:plan:fictional",
        "region": region,
        "currency": "USD",
        "source_date": "2026-01-02",
        "terms": {
            "monthly_price": {"value": price, "effective_from": effective, "effective_to": None,
                              "unknown_reason": None, "effective_from_unknown_reason": None,
                              "effective_to_unknown_reason": "no end date stated"},
            "entitlement": {"value": "fictional-access", "effective_from": effective,
                            "effective_to": None, "unknown_reason": None,
                            "effective_from_unknown_reason": None,
                            "effective_to_unknown_reason": "no end date stated"},
        },
    }


def decisions(obs, **changes):
    result = [{"field": field, "intended_use": USE, "allowed": True, "synthetic": True}
              for field in ("plan_id", "region", "currency", "source_date",
                            *(f"terms.{name}" for name in obs["terms"]))]
    for item in result:
        item.update(changes)
    return result


class SyntheticPlansTest(unittest.TestCase):
    def test_regions_remain_separate(self):
        north, south = observation("north"), observation("south")
        a = intake_plan(north, decisions(north), USE, "2026-01-03")
        b = intake_plan(south, decisions(south), USE, "2026-01-03")
        self.assertEqual(a["proposal"]["region"], "north")
        self.assertEqual(b["proposal"]["region"], "south")

    def test_dated_term_change_is_proposal_only(self):
        old = observation()
        new = observation(price="12.00", effective="2026-02-01")
        prior = copy.deepcopy(old)
        snapshot = copy.deepcopy(prior)
        out = intake_plan(new, decisions(new), USE, "2026-02-03", previous=prior)
        self.assertEqual(out["status"], "review_proposal")
        self.assertEqual(out["proposal"]["terms"]["monthly_price"]["effective_from"], "2026-02-01")
        self.assertEqual(prior, snapshot)

    def test_absent_fact_requires_reason_and_stays_unknown(self):
        obs = observation()
        obs["terms"]["end_date"] = {
            "value": None, "unknown_reason": "not stated",
            "effective_from": None, "effective_to": None,
            "effective_from_unknown_reason": "not stated",
            "effective_to_unknown_reason": "not stated",
        }
        out = intake_plan(obs, decisions(obs), USE, "2026-01-03")
        self.assertIsNone(out["proposal"]["terms"]["end_date"]["value"])
        obs["terms"]["end_date"].pop("unknown_reason")
        with self.assertRaises(SyntheticPlanError):
            intake_plan(obs, decisions(obs), USE, "2026-01-03")
        obs["terms"]["end_date"]["unknown_reason"] = "not stated"
        obs["terms"]["monthly_price"].pop("effective_to_unknown_reason")
        with self.assertRaises(SyntheticPlanError):
            intake_plan(obs, decisions(obs), USE, "2026-01-03")

    def test_missing_or_denied_permission_fails_closed(self):
        obs = observation()
        ds = decisions(obs)
        with self.assertRaises(SyntheticPlanError):
            intake_plan(obs, ds[:-1], USE, "2026-01-03")
        denied = decisions(obs)
        denied[0]["allowed"] = False
        with self.assertRaises(SyntheticPlanError):
            intake_plan(obs, denied, USE, "2026-01-03")

    def test_unchanged_records_only_check_date(self):
        obs = observation()
        out = intake_plan(obs, decisions(obs), USE, "2026-01-03", previous=copy.deepcopy(obs))
        self.assertEqual(out["status"], "unchanged")
        self.assertEqual(out["checked_at"], "2026-01-03")
        self.assertEqual(set(out), {"synthetic", "status", "checked_at"})


if __name__ == "__main__":
    unittest.main()
