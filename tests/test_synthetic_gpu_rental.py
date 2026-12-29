"""Offline behavior tests for the invented GPU rental comparison adapter."""
from dataclasses import dataclass
import unittest

from src.synthetic_gpu_rental import RentalError, compare_offers

_DEFAULT_DECIDER = object()


@dataclass
class Decision:
    allowed: bool


class RentalAdapterTests(unittest.TestCase):
    def offer(self, **changes):
        item = {
            "offer_id": "synthetic:offer:alpha",
            "source_id": "synthetic:source:alpha",
            "material_id": "synthetic:daily-file",
            "provider": "Synthetic Cloud",
            "region": "east",
            "gpu_count": 4,
            "billing_unit": "hour",
            "currency": "USD",
            "source_date": "2026-12-28",
            "commitment": "on_demand",
            "price": "2.50",
            "synthetic": True,
        }
        item.update(changes)
        return item

    def allow(self, request):
        return Decision(True)

    def run_pair(self, first=None, second=None, decide=_DEFAULT_DECIDER):
        return compare_offers([first or self.offer()], [second or self.offer(
            offer_id="synthetic:offer:beta", source_id="synthetic:source:beta",
            material_id="synthetic:daily-api", price="3.00", source_date="2026-12-29")],
            check_date="2026-12-29", decide=self.allow if decide is _DEFAULT_DECIDER else decide)

    def test_changed_compatible_offer_is_review_proposal_with_both_provenances(self):
        result = self.run_pair()
        self.assertTrue(result["synthetic"])
        row = result["rows"][0]
        self.assertEqual(row["status"], "changed")
        self.assertTrue(row["proposal"]["requires_human_review"])
        self.assertEqual(row["primary"]["source_id"], "synthetic:source:alpha")
        self.assertEqual(row["comparison"]["source_id"], "synthetic:source:beta")
        self.assertEqual({row["primary"]["source_date"], row["comparison"]["source_date"]},
                         {"2026-12-28", "2026-12-29"})
        self.assertEqual({row["primary"]["price"], row["comparison"]["price"]}, {"2.50", "3.00"})

    def test_unchanged_reports_check_without_rewriting_source_dates(self):
        second = self.offer(offer_id="synthetic:offer:beta", source_id="synthetic:source:beta",
                            material_id="synthetic:daily-api", source_date="2026-12-29", price="2.50")
        result = self.run_pair(second=second)
        row = result["rows"][0]
        self.assertEqual(row["status"], "unchanged")
        self.assertEqual(row["check_date"], "2026-12-29")
        self.assertEqual({row["primary"]["source_date"], row["comparison"]["source_date"]},
                         {"2026-12-28", "2026-12-29"})
        self.assertIsNone(row["proposal"])

    def test_mismatched_terms_are_not_compared(self):
        dimensions = ("provider", "region", "gpu_count", "billing_unit", "currency", "commitment")
        for field in dimensions:
            with self.subTest(field=field):
                changed = self.offer(offer_id="synthetic:offer:beta", source_id="synthetic:source:beta",
                                     material_id="synthetic:daily-api", **{field: "other" if field != "gpu_count" else 8})
                result = self.run_pair(second=changed)
                self.assertEqual(len(result["rows"]), 2)
                self.assertEqual({row["status"] for row in result["rows"]}, {"unmatched"})

    def test_multiple_compatible_comparison_offers_remain_ambiguous(self):
        first = self.offer()
        second = self.offer(offer_id="synthetic:offer:beta", source_id="synthetic:source:beta",
                            material_id="synthetic:daily-api", price="3.00")
        third = self.offer(offer_id="synthetic:offer:gamma", source_id="synthetic:source:gamma",
                           material_id="synthetic:daily-api", price="4.00")
        result = compare_offers([first], [second, third], check_date="2026-12-29", decide=self.allow)
        self.assertEqual(len(result["rows"]), 1)
        self.assertEqual(result["rows"][0]["status"], "ambiguous")
        self.assertEqual({o["offer_id"] for o in result["rows"][0]["comparison"]},
                         {"synthetic:offer:beta", "synthetic:offer:gamma"})

    def test_missing_or_malformed_offer_fails_closed(self):
        for bad in (self.offer(synthetic=False), self.offer(gpu_count=True), self.offer(price=2.5),
                    self.offer(source_date="not-a-date"), self.offer(region="")):
            with self.subTest(bad=bad):
                with self.assertRaises(RentalError):
                    self.run_pair(first=bad)
        bad = self.offer()
        del bad["currency"]
        with self.assertRaises(RentalError):
            self.run_pair(first=bad)

    def test_permission_denial_missing_decision_and_exception_fail_closed(self):
        denied = lambda request: Decision(False)
        missing = lambda request: None
        failing = lambda request: (_ for _ in ()).throw(RuntimeError("private detail"))
        for decider in (denied, missing, failing, None):
            with self.subTest(decider=decider):
                with self.assertRaises(RentalError):
                    self.run_pair(decide=decider)

    def test_permissions_are_checked_for_source_and_each_field(self):
        requests = []
        result = self.run_pair(decide=lambda request: requests.append(request) or Decision(True))
        self.assertTrue(result["synthetic"])
        self.assertGreater(len(requests), 0)
        self.assertTrue(all(r["operation"] == "internal_research" for r in requests))
        self.assertTrue(all(r["fields"][0]["sources"] for r in requests))
        self.assertTrue(all(r["synthetic"] is True and r["production"] is False for r in requests))

    def test_field_specific_permission_denial_fails_closed(self):
        seen = []

        def deny_one_field(request):
            seen.append(request["fields"][0]["path"])
            return Decision(request["fields"][0]["path"] != "price")

        with self.assertRaises(RentalError):
            self.run_pair(decide=deny_one_field)
        self.assertIn("price", seen)


if __name__ == "__main__":
    unittest.main()
