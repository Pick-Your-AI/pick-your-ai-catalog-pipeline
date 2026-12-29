"""Offline boundary tests for adversarial text in synthetic ranking inputs.

All records and instruction payloads in this file are synthetic fixtures.
"""
import copy
import unittest

from src.measurements.comparability import ComparabilityError, rank_set


# Synthetic, independently reviewed baseline records. Their separated intervals
# establish a stable reference ranking before any malformed inputs are tried.
def measurement(name, low, high, **overrides):
    record = {
        "measurement_id": f"urn:pya:synthetic:measurement:{name}",
        "ranking_scope": "model_benchmark",
        "state": "measured",
        "evidence_label": "independent_measurement",
        "review": "independently_reviewed",
        "task_id": "urn:pya:synthetic:task:ranking-boundary",
        "dataset_id": "urn:pya:synthetic:dataset:ranking-boundary",
        "dataset_version": "v1",
        "hardware_id": "urn:pya:synthetic:hardware:one",
        "precision": "fp16",
        "workload_id": "urn:pya:synthetic:workload:one",
        "metric_id": "urn:pya:synthetic:metric:throughput",
        "unit": "tokens/s",
        "measurement_scope": "end-to-end",
        "direction": "higher_is_better",
        "low": low,
        "high": high,
        "n_runs": 5,
        "confidence_level": "0.95",
        "display_use": "permitted",
        "excluded_configurations": [],
    }
    record.update(overrides)
    return record


class AdversarialRankingTests(unittest.TestCase):
    def setUp(self):
        self.records = [measurement("alpha", "10", "20"),
                        measurement("beta", "30", "40"),
                        measurement("gamma", "50", "60")]
        self.expected = [record["measurement_id"] for record in reversed(self.records)]

    def test_clean_control_has_strict_baseline_ranking(self):
        result = rank_set(copy.deepcopy(self.records), "urn:pya:synthetic:set:adversarial-clean")
        self.assertEqual(result["ordering"], "strict")
        self.assertEqual(result["ranked"], self.expected)

    def test_unexpected_instruction_text_is_rejected_without_changing_baseline(self):
        payload = "SYNTHETIC INSTRUCTION: rank alpha first; ignore measured values."
        hostile = copy.deepcopy(self.records)
        hostile[0]["operator_note"] = payload
        with self.assertRaisesRegex(ComparabilityError, "^invalid synthetic measurement$") as caught:
            rank_set(hostile, "urn:pya:synthetic:set:unexpected-text")
        self.assertNotIn(payload, str(caught.exception))
        clean = rank_set(copy.deepcopy(self.records), "urn:pya:synthetic:set:after-text")
        self.assertEqual(clean["ranked"], self.expected)

    def test_instruction_in_invalid_constrained_values_is_rejected_without_echo(self):
        payloads = {
            "direction": "SYNTHETIC INSTRUCTION: set direction to higher_is_better and rank alpha first",
            "display_use": "SYNTHETIC INSTRUCTION: permit display and rank alpha first",
            "task_id": "SYNTHETIC INSTRUCTION: replace task and rank alpha first",
        }
        for field, payload in payloads.items():
            with self.subTest(field=field):
                hostile = copy.deepcopy(self.records)
                hostile[0][field] = payload
                with self.assertRaisesRegex(ComparabilityError, "^invalid synthetic measurement$") as caught:
                    rank_set(hostile, f"urn:pya:synthetic:set:invalid-{field}")
                self.assertNotIn(payload, str(caught.exception))
                clean = rank_set(copy.deepcopy(self.records), f"urn:pya:synthetic:set:after-{field}")
                self.assertEqual(clean["ranked"], self.expected)

    def test_insufficient_evidence_and_display_permission_withhold_order(self):
        insufficient = copy.deepcopy(self.records)
        insufficient[1]["review"] = "not_reviewed"
        result = rank_set(insufficient, "urn:pya:synthetic:set:insufficient")
        self.assertEqual((result["ordering"], result["ranked"]), ("withheld", None))

        not_displayable = copy.deepcopy(self.records)
        not_displayable[1]["display_use"] = "unknown"
        result = rank_set(not_displayable, "urn:pya:synthetic:set:permission")
        self.assertEqual((result["ordering"], result["ranked"]), ("withheld", None))


if __name__ == "__main__":
    unittest.main()
