"""Offline behavior tests for invented Area 3 local-model metadata."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.synthetic_local_models import evaluate  # noqa: E402


SOURCE = "urn:pya:synthetic:source:imaginary-lab"
USE = "offline_fixture_review"
FIELDS = ["id", "revision", "license", "size_bytes", "source_date"]


def record():
    return {
        "id": "urn:pya:synthetic:model:paper-kite",
        "revision": "urn:pya:synthetic:revision:paper-kite-a1",
        "license": "Imaginary Community Terms 0.1",
        "size_bytes": 731,
        "source_date": "2026-12-12",
    }


def decision():
    return {"synthetic": True, "source_id": SOURCE, "intended_use": USE,
            "allowed": True, "fields": list(FIELDS)}


class SyntheticLocalModelsTests(unittest.TestCase):
    def run_evaluate(self, records=None, permission=None, **kwargs):
        return evaluate([record()] if records is None else records,
                        decision() if permission is None else permission,
                        source_id=SOURCE, intended_use=USE,
                        checked_on="2026-12-29", **kwargs)

    def test_valid_input_keeps_provenance_and_original_date(self):
        result = self.run_evaluate()
        self.assertTrue(result["synthetic"])
        self.assertIn(SOURCE, str(result))
        self.assertIn("2026-12-12", str(result))

    def test_required_metadata_fields_cannot_be_absent(self):
        for key in FIELDS:
            candidate = record()
            del candidate[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.run_evaluate(records=[candidate])

    def test_permission_must_be_explicit_and_in_scope(self):
        with self.assertRaises(ValueError):
            evaluate([record()], None, source_id=SOURCE, intended_use=USE,
                     checked_on="2026-12-29")
        for mutate in (
            lambda p: p.update(allowed=False),
            lambda p: p.update(synthetic=False),
            lambda p: p.update(source_id="urn:pya:synthetic:source:elsewhere"),
            lambda p: p.update(intended_use="different_use"),
            lambda p: p.update(fields=FIELDS[:-1]),
            lambda p: p.update(fields=[[]]),
            lambda p: p.pop("allowed"),
            lambda p: p.update(extra="unreviewed"),
        ):
            p = decision(); mutate(p)
            with self.subTest(permission=p), self.assertRaises(ValueError):
                self.run_evaluate(permission=p)

    def test_unapproved_popularity_and_score_fields_are_rejected(self):
        for key in ("downloads", "popularity", "score", "trending"):
            candidate = record(); candidate[key] = 17
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.run_evaluate(records=[candidate])

    def test_unchanged_and_changed_prior_data(self):
        unchanged = self.run_evaluate(prior=[record()])
        self.assertEqual(unchanged, {"check_date": "2026-12-29"})
        changed_record = record(); changed_record["size_bytes"] = 732
        changed = self.run_evaluate(records=[changed_record], prior=[record()])
        self.assertTrue(changed["synthetic"])
        self.assertIn("review", str(changed).lower())
        self.assertNotIn("published", str(changed).lower())

    def test_changed_proposal_preserves_original_source_date(self):
        candidate = record(); candidate["size_bytes"] += 1
        result = self.run_evaluate(records=[candidate], prior=[record()])
        self.assertEqual(result["records"][0]["source_date"], "2026-12-12")
        self.assertEqual(result["prior_source_dates"][candidate["id"]], "2026-12-12")


if __name__ == "__main__":
    unittest.main()
