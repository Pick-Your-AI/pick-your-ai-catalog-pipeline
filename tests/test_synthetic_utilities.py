"""Offline synthetic utility tariff and quote validation tests."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from synthetic_utilities import (  # noqa: E402
    UtilityDataError,
    compare_observation,
    validate_quote,
    validate_tariff,
)


FIELDS_TARIFF = ("region", "currency", "unit", "effective_start", "effective_end", "rate")
FIELDS_QUOTE = ("date", "base", "quote", "direction", "rate")


def granted(fields, use="synthetic_fixture"):
    return {field: [use, "comparison"] for field in fields}


def tariff(**updates):
    record = dict(synthetic=True, permissions=granted(FIELDS_TARIFF), region="north",
                  currency="USD", unit="USD/kWh", effective_start="2026-01-01",
                  effective_end="2026-01-31", rate="0.12", source_date="2026-01-02")
    record.update(updates)
    return record


def quote(**updates):
    record = dict(synthetic=True, permissions=granted(FIELDS_QUOTE), date="2026-01-02",
                  base="USD", quote="EUR", direction="base_to_quote", rate="0.92",
                  source_date="2026-01-02")
    record.update(updates)
    return record


class SyntheticUtilitiesTests(unittest.TestCase):
    def test_tariffs_keep_region_period_currency_and_unit_distinct(self):
        a = validate_tariff(tariff())
        b = validate_tariff(tariff(region="south", effective_start="2026-02-01", effective_end="2026-02-28"))
        self.assertEqual((a["region"], a["effective_start"], a["currency"], a["unit"]),
                         ("north", "2026-01-01", "USD", "USD/kWh"))
        self.assertNotEqual(a, b)

    def test_quote_direction_is_preserved(self):
        self.assertEqual(validate_quote(quote())["direction"], "base_to_quote")
        self.assertEqual(validate_quote(quote(direction="quote_to_base"))["direction"], "quote_to_base")
        with self.assertRaises(UtilityDataError):
            validate_quote(quote(direction="either"))

    def test_rejects_malformed_or_ambiguous_dates_periods_and_units(self):
        for record in (tariff(effective_start="01/02/2026"), tariff(effective_start="2026-02-30"),
                       tariff(effective_start="2026-01-02", effective_end="2026-01-01"), tariff(unit="energy"),
                       tariff(currency="US dollars"), quote(date="2026-1-2"), quote(date="tomorrow")):
            with self.subTest(record=record):
                with self.assertRaises(UtilityDataError):
                    (validate_quote if "date" in record else validate_tariff)(record)

    def test_permission_required_per_field_and_use(self):
        for record, validator, field in ((tariff(), validate_tariff, "unit"),
                                         (quote(), validate_quote, "direction")):
            missing = deepcopy(record)
            missing["permissions"].pop(field)
            unclear = deepcopy(record)
            unclear["permissions"][field] = ["display"]
            for denied in (missing, unclear):
                with self.assertRaises(UtilityDataError):
                    validator(denied)

    def test_comparison_use_requires_its_own_field_permission(self):
        current = tariff()
        current["permissions"]["rate"] = ["synthetic_fixture"]
        before = deepcopy(current)
        with self.assertRaises(UtilityDataError):
            compare_observation(current, tariff(), check_date="2026-02-01", kind="tariff")
        self.assertEqual(current, before)

    def test_unchanged_comparison_records_only_check_date(self):
        result = compare_observation(tariff(), tariff(), check_date="2026-02-01", kind="tariff")
        self.assertEqual(result, {"status": "unchanged", "check_date": "2026-02-01"})

    def test_change_proposes_review_retaining_source_dates_without_mutation(self):
        approved = tariff()
        before = deepcopy(approved)
        current = tariff(rate="0.14", effective_start="2026-02-01", effective_end="2026-02-28")
        result = compare_observation(current, approved, check_date="2026-02-02", kind="tariff")
        self.assertEqual(approved, before)
        self.assertEqual(result["status"], "review_proposal")
        self.assertEqual(result["source_dates"], [
            {"effective_start": "2026-02-01", "effective_end": "2026-02-28"},
            {"effective_start": "2026-01-01", "effective_end": "2026-01-31"},
        ])


if __name__ == "__main__":
    unittest.main()
