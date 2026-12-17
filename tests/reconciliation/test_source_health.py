"""Synthetic source-health history tests; no external IO or live privileges."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.reconciliation import ReconciliationError, assess_scan
from src.reconciliation.health import assess_source_health

BASE = "urn:pya:synthetic:"


def page(cursor="page:0", next_cursor=None, status="ok", ids=("record:a",)):
    return {"cursor": BASE + cursor, "next_cursor": BASE + next_cursor if next_cursor else None,
            "status": status, "record_ids": [BASE + i for i in ids]}


def report(n, mode="full", status="ok", attempts=0, ids=("record:a",), prior=None,
           partial=False, source="source:fictional"):
    """One assess_scan() report for scan number n of a fictitious source."""
    if partial:
        pages = [page(next_cursor="page:1", ids=ids)]
    elif status == "ok":
        pages = [page(ids=ids)]
    else:
        pages = [page(next_cursor="page:1", ids=ids), page("page:1", status=status, ids=())]
    scan = {"schema_version": "reconciliation-draft-0.1.0", "synthetic": True,
            "source_id": BASE + source, "scan_id": BASE + f"scan:{n}",
            "window_id": BASE + f"window:{n}", "mode": mode,
            "root_cursor": BASE + "page:0", "start_cursor": BASE + "page:0",
            "attempts": attempts, "pages": pages}
    return assess_scan(scan, retry_budget=3, prior_complete_count=prior)


class SourceHealthTests(unittest.TestCase):
    def test_complete_history_is_healthy_and_keeps_safety_markers(self):
        result = assess_source_health([report(1), report(2)], persistent_after=3)
        self.assertEqual(result["state"], "healthy")
        self.assertFalse(result["health_review_required"])
        self.assertEqual(result["last_complete_full_scan_id"], BASE + "scan:2")
        self.assertEqual(result["scans_since_complete_full"], 0)
        self.assertIsNone(result["resume_cursor"])
        for key, value in (("synthetic", True), ("publication_eligible", False),
                           ("deletion_inferred", False), ("withdrawal_inferred", False),
                           ("last_known_preserved", True), ("freshness_status_changed", False),
                           ("resume_cursor_committed", False)):
            self.assertIs(result[key], value)

    def test_repeated_parse_failure_becomes_persistent_only_at_caller_threshold(self):
        history = [report(1), report(2, status="parse_error"), report(3, status="parse_error")]
        below = assess_source_health(history, persistent_after=3)
        self.assertEqual(below["state"], "degraded")
        self.assertEqual(below["consecutive_failures"], 2)
        self.assertFalse(below["persistent_failure"])
        at = assess_source_health(history + [report(4, status="parse_error")], persistent_after=3)
        self.assertEqual(at["state"], "persistent_failure")
        self.assertEqual(at["next_action"], "repair_adapter_and_requalify_parser_before_resume")
        self.assertEqual(at["last_complete_full_scan_id"], BASE + "scan:1")
        self.assertEqual(at["scans_since_complete_full"], 3)
        self.assertEqual(at["resume_cursor"], BASE + "page:1")
        self.assertFalse(at["resume_cursor_committed"])

    def test_each_persistent_failure_kind_has_its_own_action_and_never_infers_removal(self):
        for status, action in (("broken_link", "review_source_locator_without_inferring_removal"),
                               ("transport_error", "escalate_persistent_transport_failure")):
            result = assess_source_health([report(1, status=status), report(2, status=status)],
                                          persistent_after=2)
            self.assertEqual((result["state"], result["next_action"]), ("persistent_failure", action))
            self.assertIsNone(result["last_complete_scan_id"])
            self.assertFalse(result["deletion_inferred"])
            self.assertFalse(result["withdrawal_inferred"])

    def test_streak_counts_only_the_same_trailing_failure(self):
        history = [report(1, status="parse_error"), report(2, status="parse_error"),
                   report(3, status="transport_error")]
        result = assess_source_health(history, persistent_after=2)
        self.assertEqual(result["consecutive_failures"], 1)
        self.assertEqual(result["state"], "degraded")
        interrupted = [report(1, status="parse_error"), report(2),
                       report(3, status="parse_error")]
        self.assertFalse(assess_source_health(interrupted, persistent_after=2)["persistent_failure"])

    def test_quota_pause_never_becomes_a_persistent_failure(self):
        history = [report(n, status="quota_paused") for n in range(1, 6)]
        result = assess_source_health(history, persistent_after=2)
        self.assertEqual(result["state"], "quota_paused")
        self.assertEqual(result["next_action"], "await_quota_reset_and_recheck_rights")
        self.assertEqual(result["consecutive_failures"], 5)
        self.assertFalse(result["persistent_failure"])

    def test_per_scan_retry_escalation_is_kept_separate_from_persistence(self):
        result = assess_source_health([report(1), report(2, status="transport_error", attempts=3)],
                                      persistent_after=3)
        self.assertEqual(result["state"], "escalate")
        self.assertEqual(result["next_action"], "escalate_failure_without_advancing_checkpoint")
        self.assertFalse(result["persistent_failure"])

    def test_recovery_after_adapter_repair_requires_review_and_full_scan(self):
        failing = [report(1), report(2, status="parse_error"), report(3, status="parse_error")]
        full = assess_source_health(failing + [report(4)], persistent_after=2)
        self.assertEqual(full["state"], "recovered")
        self.assertEqual(full["next_action"], "review_observations_from_recovered_window")
        self.assertTrue(full["health_review_required"])
        incremental = assess_source_health(failing + [report(4, mode="incremental")],
                                           persistent_after=2)
        self.assertEqual(incremental["state"], "recovered")
        self.assertEqual(incremental["next_action"], "run_complete_full_scan_to_close_gap_window")
        self.assertEqual(incremental["last_complete_scan_id"], BASE + "scan:4")
        self.assertEqual(incremental["last_complete_full_scan_id"], BASE + "scan:1")
        self.assertEqual(incremental["scans_since_complete_full"], 3)

    def test_partial_window_resumes_from_proposed_cursor(self):
        result = assess_source_health([report(1), report(2, partial=True)], persistent_after=2)
        self.assertEqual(result["state"], "partial")
        self.assertEqual(result["resume_cursor"], BASE + "page:1")
        self.assertFalse(result["resume_cursor_committed"])

    def test_count_change_is_a_review_reason_not_a_deletion(self):
        history = [report(1, ids=("record:a", "record:b")), report(2, prior=2)]
        result = assess_source_health(history, persistent_after=2)
        self.assertEqual(result["state"], "healthy")
        self.assertEqual(result["count_change_scan_ids"], [BASE + "scan:2"])
        self.assertEqual(result["review_reasons"], ["record_count_changed"])
        self.assertTrue(result["health_review_required"])
        self.assertFalse(result["deletion_inferred"])

    def test_mixed_sources_duplicate_scans_and_bad_bounds_fail_closed(self):
        with self.assertRaises(ReconciliationError):
            assess_source_health([report(1), report(2, source="source:other")], persistent_after=2)
        with self.assertRaises(ReconciliationError):
            assess_source_health([report(1), report(1)], persistent_after=2)
        for bound in (None, 1, 21, True, 2.0, "3"):
            with self.assertRaises(ReconciliationError):
                assess_source_health([report(1)], persistent_after=bound)
        for reports in ([], (report(1),), [report(1)] * 65, None):
            with self.assertRaises(ReconciliationError):
                assess_source_health(reports, persistent_after=2)

    def test_contradictory_or_unknown_reports_fail_closed(self):
        good = report(1)
        cases = []
        for key, value in (("mode", "nightly"), ("synthetic", False), ("deletion_inferred", True),
                           ("status", "partial"), ("failure", "parse_error"), ("extra", 1)):
            bad = deepcopy(good)
            bad[key] = value
            cases.append(bad)
        missing = deepcopy(good)
        del missing["mode"]
        cases.append(missing)

        class Sub(dict):
            pass
        cases += [Sub(good), "report", None]
        for bad in cases:
            with self.assertRaises(ReconciliationError):
                assess_source_health([bad], persistent_after=2)

    def test_inputs_are_not_mutated_and_results_are_deterministic(self):
        history = [report(1), report(2, status="parse_error"), report(3, status="parse_error")]
        before = deepcopy(history)
        first = assess_source_health(history, persistent_after=2)
        self.assertEqual(history, before)
        self.assertEqual(first, assess_source_health(deepcopy(history), persistent_after=2))

    def test_recovery_gap_stays_open_across_incrementals_until_complete_full_scan(self):
        history = [
            report(1),
            report(2, status="quota_paused"),
            report(3, mode="incremental"),
            report(4, mode="incremental"),
        ]
        second_inc = assess_source_health(history, persistent_after=2)
        self.assertEqual(second_inc["state"], "recovered")
        self.assertEqual(second_inc["next_action"], "run_complete_full_scan_to_close_gap_window")
        self.assertTrue(second_inc["health_review_required"])
        self.assertIn("recovered", second_inc["review_reasons"])

        closing_full = assess_source_health(history + [report(5)], persistent_after=2)
        self.assertEqual(closing_full["state"], "recovered")
        self.assertEqual(closing_full["next_action"], "review_observations_from_recovered_window")
        self.assertTrue(closing_full["health_review_required"])

        after_close = assess_source_health(history + [report(5), report(6)], persistent_after=2)
        self.assertEqual(after_close["state"], "healthy")
        self.assertFalse(after_close["health_review_required"])

    def test_earlier_count_change_stays_in_review_reasons_after_later_unchanged_scan(self):
        history = [
            report(1, ids=("record:a", "record:b")),
            report(2, prior=2),
            report(3, prior=1),
        ]
        result = assess_source_health(history, persistent_after=2)
        self.assertEqual(result["state"], "healthy")
        self.assertEqual(result["count_change_scan_ids"], [BASE + "scan:2"])
        self.assertIn("record_count_changed", result["review_reasons"])
        self.assertTrue(result["health_review_required"])

    def test_incremental_only_history_flags_missing_full_baseline(self):
        history = [report(1, mode="incremental"), report(2, mode="incremental")]
        result = assess_source_health(history, persistent_after=2)
        self.assertEqual(result["state"], "healthy")
        self.assertEqual(result["scans_since_complete_full"], 2)
        self.assertIsNone(result["last_complete_full_scan_id"])
        self.assertIn("missing_full_baseline", result["review_reasons"])
        self.assertTrue(result["health_review_required"])

    def test_non_string_colliding_dict_key_fails_before_eq(self):
        class CollidingKey:
            def __hash__(self):
                return hash("mode")

            def __eq__(self, other):
                raise AssertionError("custom __eq__ should never run")

        bad = deepcopy(report(1))
        del bad["mode"]
        bad[CollidingKey()] = "full"
        with self.assertRaises(ReconciliationError):
            assess_source_health([bad], persistent_after=2)


if __name__ == "__main__":
    unittest.main()
