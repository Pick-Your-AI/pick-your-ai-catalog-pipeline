"""Offline, fictional fixtures for CP-04.04 synthetic score intake."""
import copy
import math
import unittest

from src.synthetic_scores import IntakeError, ingest


def score(**overrides):
    item = {
        "id": "urn:pya:synthetic:score:one",
        "source_date": "2026-12-20",
        "benchmark": "urn:pya:synthetic:benchmark:fictional",
        "version": "v1",
        "metric": "accuracy",
        "unit": "%",
        "conditions": {"dataset": "urn:pya:synthetic:dataset:one", "hardware": "fictional-1"},
        "value": "91.2",
    }
    item.update(overrides)
    return item


def permissions(records, use="show"):
    return {r["id"]: {field: {use: True} for field in r} for r in records}


class SyntheticScoreIntakeTests(unittest.TestCase):
    def run_intake(self, records=None, **kwargs):
        records = [score()] if records is None else records
        defaults = {"permissions": permissions(records), "requested_use": "show",
                    "checked_on": "2026-12-29"}
        defaults.update(kwargs)
        return ingest(records, **defaults)

    def test_different_versions_metrics_and_conditions_remain_separate_proposals(self):
        first = score()
        second = score(id="urn:pya:synthetic:score:two", version="v2",
                       metric="latency", unit="ms", conditions={"dataset": "fictional-2"})
        result = self.run_intake([first, second])
        self.assertEqual(result["status"], "review_required")
        self.assertEqual(result["proposal"]["records"], [first, second])
        self.assertFalse(result["published"])

    def test_missing_measurement_facts_and_records_fail_closed(self):
        for field in ("source_date", "version", "metric", "unit", "conditions", "value"):
            with self.subTest(field=field):
                item = score()
                del item[field]
                with self.assertRaises(IntakeError):
                    self.run_intake([item], permissions={item["id"]: {}})
        with self.assertRaises(IntakeError):
            self.run_intake([])

    def test_only_synthetic_identities_and_finite_values_are_accepted(self):
        for changes in (
            {"id": "real-score-1"},
            {"benchmark": "vendor-benchmark"},
            {"value": math.nan},
            {"value": "   "},
        ):
            item = score(**changes)
            with self.subTest(changes=changes), self.assertRaises(IntakeError):
                self.run_intake([item])

    def test_permission_must_be_explicit_for_each_field_and_use(self):
        item = score()
        denied = permissions([item])
        denied[item["id"]]["value"]["show"] = False
        for candidate in (denied, {}):
            with self.subTest(candidate=candidate):
                with self.assertRaises(IntakeError):
                    self.run_intake([item], permissions=candidate)
        with self.assertRaises(IntakeError):
            self.run_intake([item], permissions=permissions([item], "keep"), requested_use="show")

    def test_refused_permission_has_no_side_effect_on_prior(self):
        item = score()
        prior = {"id": "fixture-old", "records": [copy.deepcopy(item)]}
        before = copy.deepcopy(prior)
        allowed = permissions([item])
        allowed[item["id"]]["conditions"]["show"] = False
        with self.assertRaises(IntakeError):
            self.run_intake([item], permissions=allowed, prior=prior)
        self.assertEqual(prior, before)

    def test_manual_intake_is_required_for_manual_only_source(self):
        with self.assertRaises(IntakeError):
            self.run_intake(requires_manual=True)
        out = self.run_intake(requires_manual=True, manual=True)
        self.assertEqual(out["status"], "review_required")

    def test_unchanged_fixture_records_only_check_date_and_preserves_source_date(self):
        item = score()
        prior = {"id": "fixture-old", "records": [copy.deepcopy(item)]}
        before = copy.deepcopy(prior)
        out = self.run_intake([item], prior=prior)
        self.assertEqual(out, {"status": "unchanged", "checked_on": "2026-12-29",
                               "source_dates": ["2026-12-20"], "published": False})
        self.assertEqual(prior, before)

    def test_changed_fixture_returns_review_proposal_without_publication(self):
        old = score()
        new = score(value="92.0")
        prior = {"id": "fixture-old", "records": [old]}
        out = self.run_intake([new], prior=prior)
        self.assertEqual(out["status"], "review_required")
        self.assertEqual(out["proposal"]["prior_id"], "fixture-old")
        self.assertEqual(out["proposal"]["records"], [new])
        self.assertFalse(out["published"])
        self.assertEqual(prior["records"], [old])


if __name__ == "__main__":
    unittest.main()
