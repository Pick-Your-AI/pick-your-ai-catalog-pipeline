"""Offline tests for synthetic, manual candidate mapping proposals."""
from __future__ import annotations

from pathlib import Path
import copy
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.synthetic_names import SyntheticNamesError, compare, propose  # noqa: E402

P = "urn:pya:synthetic:"
TASK = "invented task alpha"
SOURCE_DATE = "2026-12-20"


def grants(fields=("task", "name", "provenance", "source_date", "id", "synthetic"), uses=("internal_use",)):
    return {field: {"synthetic": True, "status": "explicit", "uses": list(uses)} for field in fields}


def candidate(suffix, name=TASK, **extra):
    return {"synthetic": True, "id": P + "candidate:" + suffix, "name": name,
            "provenance": P + "manual:" + suffix, "source_date": SOURCE_DATE, **extra}


def snapshot(suffix="one", source_date=SOURCE_DATE, value="x"):
    return {"synthetic": True, "id": P + "observation:" + suffix,
            "source_date": source_date, "value": value}


class ProposeTests(unittest.TestCase):
    def test_exact_name_and_multiple_candidates_remain_unresolved(self):
        got = propose(TASK, [candidate("one"), candidate("two")], grants())
        self.assertEqual(len(got), 2)
        self.assertEqual([p["candidate_id"] for p in got], [P + "candidate:one", P + "candidate:two"])
        self.assertTrue(all(p["match"] == "exact_name" and p["status"] == "unresolved" for p in got))
        self.assertTrue(all(p["needs_review"] and p["approved"] is False and p["published"] is False for p in got))
        self.assertTrue(all(p["task"] == TASK and p["name"] == TASK for p in got))
        self.assertTrue(all(p["source_date"] == SOURCE_DATE and p["provenance"].startswith(P) for p in got))

    def test_ambiguous_name_candidates_are_each_proposed(self):
        got = propose(TASK, [candidate("one", "Invented Quasar"), candidate("two", "Invented Quasar")], grants())
        self.assertEqual(len(got), 2)
        self.assertTrue(all(p["needs_review"] for p in got))
        self.assertTrue(all(p["match"] == "candidate" for p in got))

    def test_missing_unclear_or_non_synthetic_permission_denied(self):
        cases = [grants(fields=("task", "name", "provenance", "source_date", "synthetic")),
                 {**grants(), "name": {"synthetic": True, "status": "unclear", "uses": ["internal_use"]}},
                 {**grants(), "id": {"synthetic": False, "status": "explicit", "uses": ["internal_use"]}}]
        for rights in cases:
            with self.subTest(rights=rights), self.assertRaises(SyntheticNamesError):
                propose(TASK, [candidate("one")], rights)

    def test_missing_requested_use_denied(self):
        with self.assertRaises(SyntheticNamesError):
            propose(TASK, [candidate("one")], grants(), use="display")

    def test_task_permission_is_required_even_without_candidates(self):
        with self.assertRaises(SyntheticNamesError):
            propose(TASK, [], grants(fields=()))

    def test_real_marked_candidate_rejected(self):
        real = candidate("one", synthetic=False)
        with self.assertRaises(SyntheticNamesError):
            propose(TASK, [real], grants())

    def test_denied_request_does_not_mutate_supplied_input(self):
        supplied = [candidate("one")]
        before = copy.deepcopy(supplied)
        with self.assertRaises(SyntheticNamesError):
            propose(TASK, supplied, grants(fields=("task", "name", "provenance", "source_date", "synthetic")))
        self.assertEqual(supplied, before)


class CompareTests(unittest.TestCase):
    def test_unchanged_snapshot_returns_only_check_date(self):
        item = snapshot()
        got = compare(item, item, checked_on="2026-12-29", permissions=grants(fields=("synthetic", "id", "source_date", "value")))
        self.assertEqual(got, {"synthetic": True, "id": item["id"], "checked_on": "2026-12-29"})

    def test_changed_snapshot_is_review_proposal_preserving_dates(self):
        old, new = snapshot(source_date="2026-12-20", value="old"), snapshot(source_date="2026-12-21", value="new")
        old_before, new_before = copy.deepcopy(old), copy.deepcopy(new)
        rights = grants(fields=("synthetic", "id", "source_date", "value"))
        got = compare(new, old, checked_on="2026-12-29", permissions=rights)
        self.assertEqual(got["status"], "unresolved")
        self.assertTrue(got["needs_review"])
        self.assertEqual(got["source_dates"], ["2026-12-20", "2026-12-21"])
        self.assertFalse(got["approved_record_changed"])
        self.assertEqual(old, old_before)
        self.assertEqual(new, new_before)

    def test_missing_permission_denies_comparison(self):
        rights = grants(fields=("synthetic", "id", "source_date"))
        with self.assertRaises(SyntheticNamesError):
            compare(snapshot(), snapshot(), checked_on="2026-12-29", permissions=rights)


if __name__ == "__main__":
    unittest.main()
