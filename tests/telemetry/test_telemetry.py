"""Synthetic offline tests of telemetry rules. No metric, alert or service is real."""
import unittest

from src.telemetry import (LabelSet, TelemetryError, budget_action, build_alert,
                           check_label_sets, correlation)

SRC = "urn:pya:synthetic:source:fictional-lab"
RUN = "urn:pya:synthetic:run:1"


class AlertTests(unittest.TestCase):
    def test_alert_has_only_enumerated_fields_and_correlation(self):
        alert = build_alert("publish_failures", "page", 3, {"run_id": RUN, "source_id": SRC})
        self.assertEqual(set(alert), {"synthetic", "metric", "severity", "value", "correlation"})
        self.assertIs(alert["synthetic"], True)
        self.assertEqual(alert["correlation"], {"run_id": RUN, "source_id": SRC})

    def test_alert_rejects_free_text_and_secret_shaped_values(self):
        for ids in ({"run_id": "Bearer abc123"}, {"run_id": "https://example.invalid/x?token=1"},
                    {"payload": RUN}, {}, {"run_id": RUN + "x" * 300},
                    None, [], {1: RUN}):
            with self.assertRaises(TelemetryError):
                build_alert("source_success", "info", 1, ids)

    def test_error_messages_do_not_echo_input(self):
        secret = "sk-live-0123456789"
        try:
            build_alert("source_success", "info", 1, {"run_id": secret})
        except TelemetryError as error:
            self.assertNotIn(secret, str(error))
        else:
            self.fail("secret-shaped identity was accepted")

    def test_alert_rejects_unknown_metric_severity_and_bad_value(self):
        for args in (("secret_payload", "info", 1), ("source_lag", "fatal", 1),
                     ("source_lag", "info", -1), ("source_lag", "info", True),
                     ("source_lag", "info", 1.5)):
            with self.assertRaises(TelemetryError):
                build_alert(*args, {"run_id": RUN})

    def test_correlation_covers_run_source_candidate_decision_release(self):
        ids = {k: f"urn:pya:synthetic:{k}:1" for k in
               ("run_id", "source_id", "candidate_id", "decision_id", "release_id")}
        self.assertEqual(correlation(**ids), ids)


class CardinalityTests(unittest.TestCase):
    def test_limit_is_required_and_enforced(self):
        labels = [LabelSet("source_success", f"urn:pya:synthetic:source:s{i}", "ok") for i in range(3)]
        self.assertEqual(check_label_sets(labels, 3), 3)
        with self.assertRaises(TelemetryError):
            check_label_sets(labels, 2)
        for bad in (None, 0, -1, True):
            with self.assertRaises(TelemetryError):
                check_label_sets(labels, bad)

    def test_repeated_label_sets_count_once(self):
        label = LabelSet("source_lag", SRC, "ok")
        self.assertEqual(check_label_sets([label] * 10, 1), 1)

    def test_unknown_or_unsafe_labels_fail(self):
        for label in (LabelSet("other", SRC, "ok"), LabelSet("source_lag", SRC, "weird"),
                      LabelSet("source_lag", "real-source-name", "ok")):
            with self.assertRaises(TelemetryError):
                check_label_sets([label], 5)
        with self.assertRaises(TelemetryError):
            check_label_sets([("source_lag", SRC, "ok")], 5)


class BudgetTests(unittest.TestCase):
    def test_ok_degrade_pause_progression(self):
        self.assertEqual(budget_action(0, 10, 8), "ok")
        self.assertEqual(budget_action(8, 10, 8), "degrade")
        self.assertEqual(budget_action(10, 10, 8), "pause")
        self.assertEqual(budget_action(99, 10), "pause")

    def test_unknown_or_invalid_ceiling_pauses(self):
        for ceiling in (None, 0, -5, "10", 1.5, True):
            self.assertEqual(budget_action(0, ceiling), "pause")

    def test_invalid_consumption_or_threshold_is_rejected(self):
        for consumed in (-1, None, "1", 1.0, True):
            with self.assertRaises(TelemetryError):
                budget_action(consumed, 10)
        with self.assertRaises(TelemetryError) as ctx:
            budget_action(1, 10, 11)
        self.assertEqual(str(ctx.exception), "Degrade threshold must not exceed the ceiling")
        for bad_degrade in ("5", True, -1):
            with self.assertRaises(TelemetryError) as ctx:
                budget_action(1, 10, bad_degrade)
            self.assertNotIn("exceed the ceiling", str(ctx.exception))


class CountBoundTests(unittest.TestCase):
    """Counts have a structural digit bound so every alert can be serialized."""

    def test_largest_bounded_count_is_accepted_and_serializes(self):
        import json
        from src.telemetry import MAX_COUNT_DIGITS
        top = 10 ** MAX_COUNT_DIGITS - 1
        alert = build_alert("cost_units", "info", top, {"run_id": RUN})
        json.dumps(alert)
        self.assertEqual(budget_action(top, top), "pause")

    def test_oversized_counts_are_rejected_with_fixed_text(self):
        from src.telemetry import MAX_COUNT_DIGITS
        for big in (10 ** MAX_COUNT_DIGITS, 10 ** 5000):
            with self.assertRaises(TelemetryError) as ctx:
                build_alert("cost_units", "info", big, {"run_id": RUN})
            self.assertNotIn("1000", str(ctx.exception))
            with self.assertRaises(TelemetryError):
                budget_action(big, 5)
            with self.assertRaises(TelemetryError):
                check_label_sets([], big)
            self.assertEqual(budget_action(1, big), "pause")

    def test_non_iterable_label_sets_raise_telemetry_error(self):
        for bad in (None, 5, LabelSet("source_success", SRC, "ok")):
            with self.assertRaises(TelemetryError):
                check_label_sets(bad, 5)


if __name__ == "__main__":
    unittest.main()
