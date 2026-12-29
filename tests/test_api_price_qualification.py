"""Offline qualification tests with invented synthetic API price observations."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.api_price_qualification import QualificationError, qualify_prices  # noqa: E402

P = "urn:pya:synthetic:api_price:"


def price(identity, *, label="model-x", start="2026-01-01", end=None,
          provider="provider-a", model="model-x", currency="USD", unit="1M tokens",
          modality="text", region="global", amount="0.25", source_id=None):
    return {
        "id": P + identity,
        "synthetic": True,
        "kind": "api_price",
        "label": label,
        "external_ids": ([{"scheme": "vendor_price", "value": source_id}] if source_id else []),
        "provider": provider, "model": model, "currency": currency,
        "unit": unit, "modality": modality, "region": region, "amount": amount,
        "effective_start": start, "effective_end": end,
    }


class QualificationTests(unittest.TestCase):
    def test_no_single_and_multiple_candidates_retain_every_left_record(self):
        left = [price("left:no", label="absent"), price("left:one", source_id="shared"),
                price("left:many", label="ambiguous")]
        right = [price("right:one", source_id="shared"), price("right:a", label="ambiguous"),
                 price("right:b", label="ambiguous")]
        report = qualify_prices(left, right)
        rows = report["records"]
        self.assertEqual([r["record_id"] for r in rows], sorted(r["id"] for r in left))
        by_id = {r["record_id"]: r for r in rows}
        self.assertEqual(by_id[P + "left:no"]["status"], "no_candidate")
        self.assertEqual(by_id[P + "left:one"]["status"], "single_candidate")
        self.assertEqual(by_id[P + "left:many"]["status"], "multiple_candidates")
        self.assertEqual(by_id[P + "left:no"]["candidates"], [])
        self.assertTrue(all(c["needs_human_review"] and c["reasons"] for r in rows for c in r["candidates"]))

    def test_deterministic_order_regardless_of_right_input_order(self):
        left = [price("left", label="shared")]
        right = [price("right:z", label="shared"), price("right:a", label="shared")]
        self.assertEqual(qualify_prices(left, right), qualify_prices(left, list(reversed(right))))

    def test_dates_are_attached_to_original_observations_including_unknown(self):
        left = [price("left:known", source_id="same", start="2025-11-02", end="2025-12-01"),
                price("left:unknown", label="unknown-date", start=None, end=None)]
        right = [price("right:known", source_id="same", start="2026-02-03", end=None)]
        rows = qualify_prices(left, right)["records"]
        by_id = {row["record_id"]: row["observation"] for row in rows}
        known = by_id[P + "left:known"]
        unknown = by_id[P + "left:unknown"]
        self.assertEqual(known["effective_start"], "2025-11-02")
        self.assertEqual(known["effective_end"], "2025-12-01")
        self.assertIsNone(unknown["effective_start"])
        self.assertIsNone(unknown["effective_end"])

    def test_incompatible_context_does_not_create_candidate_from_same_label(self):
        left = [price("left", label="shared", currency="USD")]
        right = [price("right", label="shared", currency="EUR")]
        self.assertEqual(qualify_prices(left, right)["records"][0]["status"], "no_candidate")

    def test_malformed_or_duplicate_synthetic_ids_rejected(self):
        valid = price("valid")
        for left, right in [([{"id": "bad", "kind": "api_price"}], []),
                            ([valid, deepcopy(valid)], []),
                            ([valid], [deepcopy(valid)]),
                            ([{**valid, "effective_start": "not-a-date"}], []),
                            ([{**valid, "synthetic": False}], [])]:
            with self.subTest(left=left, right=right):
                with self.assertRaises(QualificationError):
                    qualify_prices(left, right)

    def test_pair_order_does_not_hide_candidate(self):
        left = [price("z-left", label="shared")]
        right = [price("a-right", label="shared")]
        row = qualify_prices(left, right)["records"][0]
        self.assertEqual(row["status"], "single_candidate")
        self.assertEqual(row["candidates"][0]["id"], right[0]["id"])


if __name__ == "__main__":
    unittest.main()
