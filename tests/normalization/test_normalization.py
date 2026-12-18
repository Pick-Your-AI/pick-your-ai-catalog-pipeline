"""Synthetic normalization tests: exactness, rejection and state separation."""
import unittest

from src.normalization import (
    NormalizationError, TRANSFORMATION_VERSION, normalize_date, normalize_datetime,
    normalize_decimal, normalize_field, normalize_quantity, normalize_text, normalize_version)


class DecimalTests(unittest.TestCase):
    def test_large_integer_is_exact(self):
        big = "123456789012345678901234567890123456789"
        self.assertEqual(normalize_decimal(big)["canonical"], big)

    def test_scientific_notation_expands_without_rounding(self):
        self.assertEqual(normalize_decimal("1.5e3")["canonical"], "1500")
        self.assertEqual(normalize_decimal("2.5E-4")["canonical"], "0.00025")

    def test_price_keeps_trailing_zero(self):
        self.assertEqual(normalize_decimal("19.90")["canonical"], "19.90")
        self.assertEqual(normalize_decimal("0.1")["canonical"], "0.1")

    def test_negative_zero_is_zero(self):
        self.assertEqual(normalize_decimal("-0.0")["canonical"], "0.0")

    def test_rejects_locale_dependent_or_special_input(self):
        for bad in ("1,234.50", "1.234,50", "NaN", "Infinity", "", " 1", "1\n", "1e", "0x10", "1_000",
                    "1e99999", "١٢٣"):
            with self.subTest(bad=bad):
                with self.assertRaises(NormalizationError):
                    normalize_decimal(bad)


class QuantityTests(unittest.TestCase):
    def test_exact_conversion(self):
        r = normalize_quantity("1.5", "GiB", "information", "MiB")
        self.assertEqual((r["canonical"], r["unit"]), ("1536", "MiB"))
        self.assertEqual(normalize_quantity("2", "kW", "power")["canonical"], "2000")

    def test_decimal_and_binary_prefixes_differ(self):
        self.assertNotEqual(normalize_quantity("1", "GB", "information")["canonical"],
                            normalize_quantity("1", "GiB", "information")["canonical"])

    def test_incompatible_unit_rejected(self):
        with self.assertRaises(NormalizationError):
            normalize_quantity("5", "W", "information")
        with self.assertRaises(NormalizationError):
            normalize_quantity("5", "parsec", "information")
        with self.assertRaises(NormalizationError):
            normalize_quantity("5", "GB", "mass")
        with self.assertRaises(NormalizationError):
            normalize_quantity("5", "B", "information", "")

    def test_inexact_conversion_rejected(self):
        with self.assertRaises(NormalizationError):
            normalize_quantity("1", "ms", "duration", "h")

    def test_same_unit_keeps_precision(self):
        self.assertEqual(normalize_quantity("80.0", "GB", "information", "GB")["canonical"], "80.0")


def _sides(canonical):
    whole, _, frac = canonical.lstrip("-").partition(".")
    return len(whole), len(frac)


class MagnitudeBoundTests(unittest.TestCase):
    """One bound on the final canonical string: at most 1001 digits before the
    point and at most 1000 after it. Zero follows the same rule."""

    def assert_out_of_range(self, fn, *args):
        with self.assertRaises(NormalizationError) as cm:
            fn(*args)
        self.assertEqual(str(cm.exception), "decimal out of range")

    def test_decimal_bound_is_on_the_canonical_string(self):
        self.assertEqual(_sides(normalize_decimal("1e1000")["canonical"]), (1001, 0))
        self.assertEqual(_sides(normalize_decimal("1e-1000")["canonical"]), (1, 1000))
        self.assert_out_of_range(normalize_decimal, "1e1001")
        self.assert_out_of_range(normalize_decimal, "1e-1001")
        self.assert_out_of_range(normalize_decimal, "1.0e-1000")

    def test_zero_follows_the_same_rule(self):
        for exp in ("e-999", "e+1000", "e+999999999"):
            out = normalize_decimal("0.0" + exp)["canonical"]
            self.assertLessEqual(_sides(out)[1], 1000)
        self.assertEqual(normalize_decimal("0.0e+1000")["canonical"], "0")
        for exp in ("e-1000", "e-999999999"):
            self.assert_out_of_range(normalize_decimal, "0.0" + exp)
            self.assert_out_of_range(normalize_decimal, "1.0" + exp)

    def test_quantity_bound_is_on_the_converted_result(self):
        out = normalize_quantity("1e1001", "B", "information", "kB")["canonical"]
        self.assertEqual(out, "1" + "0" * 998)
        self.assert_out_of_range(normalize_quantity, "1e1000", "h", "duration", "ms")
        self.assert_out_of_range(normalize_quantity, "1e-1000", "B", "information", "kB")
        self.assert_out_of_range(normalize_quantity, "1e999999", "B", "information", "kB")
        self.assertEqual(normalize_quantity("0e999999", "B", "information", "kB")["canonical"], "0")

    def test_same_unit_quantity_is_checked_too(self):
        self.assertEqual(_sides(normalize_quantity("1e1000", "B", "information")["canonical"]),
                         (1001, 0))
        self.assert_out_of_range(normalize_quantity, "1e1001", "B", "information")
        self.assert_out_of_range(normalize_quantity, "1.000e-998", "B", "information")


class DateTests(unittest.TestCase):
    def test_iso_date(self):
        self.assertEqual(normalize_date("2026-02-28")["canonical"], "2026-02-28")

    def test_slash_date_needs_explicit_order(self):
        with self.assertRaises(NormalizationError):
            normalize_date("03/04/2026")
        self.assertEqual(normalize_date("03/04/2026", "dmy")["canonical"], "2026-04-03")
        self.assertEqual(normalize_date("03/04/2026", "mdy")["canonical"], "2026-03-04")

    def test_impossible_and_unparseable_dates_rejected(self):
        for bad in ("2026-02-30", "2026-13-01", "yesterday", "2026-2-3", "20260203", "", "2026-02-28\n"):
            with self.subTest(bad=bad):
                with self.assertRaises(NormalizationError):
                    normalize_date(bad)
        with self.assertRaises(NormalizationError):
            normalize_date("31/02/2026", "dmy")
        with self.assertRaises(NormalizationError):
            normalize_date("03/04/2026\n", "dmy")

    def test_datetime_requires_offset_and_converts_to_utc(self):
        self.assertEqual(normalize_datetime("2026-01-01T10:00:00+02:00")["canonical"],
                         "2026-01-01T08:00:00Z")
        self.assertEqual(normalize_datetime("2026-01-01T00:00:00.500Z")["canonical"],
                         "2026-01-01T00:00:00.5Z")
        for bad in ("2026-01-01T10:00:00", "2026-01-01 10:00:00Z", "2026-01-01T25:00:00Z",
                    "2026-01-01T10:00:00+25:00", "2026-01-01T10:00:00Z\n",
                    "0001-01-01T00:00:00+02:00", "9999-12-31T23:59:59-02:00"):
            with self.subTest(bad=bad):
                with self.assertRaises(NormalizationError):
                    normalize_datetime(bad)


    def test_datetime_low_years_are_zero_padded_and_round_trip(self):
        cases = {
            "0001-01-01T00:00:00Z": "0001-01-01T00:00:00Z",
            "0999-06-01T00:00:00Z": "0999-06-01T00:00:00Z",
            "1000-01-01T00:15:00.123456789+00:30": "0999-12-31T23:45:00.123456789Z",
            "0001-01-01T02:00:00+02:00": "0001-01-01T00:00:00Z",
            "0050-03-04T05:06:07.250-01:00": "0050-03-04T06:06:07.25Z",
            "9999-12-31T23:59:59Z": "9999-12-31T23:59:59Z",
            "9999-12-31T21:59:59.9-02:00": "9999-12-31T23:59:59.9Z",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                out = normalize_datetime(text)["canonical"]
                self.assertEqual(out, expected)
                self.assertEqual(normalize_datetime(out)["canonical"], out)
        for bad in ("0001-01-01T01:59:59+02:00", "9999-12-31T22:00:00-02:00"):
            with self.subTest(bad=bad):
                with self.assertRaises(NormalizationError):
                    normalize_datetime(bad)

class VersionAndTextTests(unittest.TestCase):
    def test_semver_kept_verbatim(self):
        r = normalize_version("1.10.0-rc.1+build.5")
        self.assertEqual((r["canonical"], r["minor"], r["prerelease"]), ("1.10.0-rc.1+build.5", 10, "rc.1"))

    def test_non_semver_not_coerced(self):
        for bad in ("1.10", "v1.2.3", "01.2.3", "latest", "", "1.2.3\n"):
            with self.subTest(bad=bad):
                with self.assertRaises(NormalizationError):
                    normalize_version(bad)

    def test_unicode_name_nfc_only(self):
        decomposed = "Café Modèle"
        out = normalize_text(f"  {decomposed} ☃ ")["canonical"]
        self.assertEqual(out, "Café Modèle ☃")

    def test_case_is_not_changed_and_controls_rejected(self):
        self.assertEqual(normalize_text("LLaMA")["canonical"], "LLaMA")
        for bad in ("a\x00b", "", "   ", "\u00a0"):
            with self.subTest(bad=bad):
                with self.assertRaises(NormalizationError):
                    normalize_text(bad)


class FieldRecordTests(unittest.TestCase):
    def test_record_keeps_input_version_and_output(self):
        r = normalize_field("decimal", "present", "1.5e3")
        self.assertEqual((r["input"], r["output"], r["transformation_version"]),
                         ("1.5e3", "1500", TRANSFORMATION_VERSION))
        self.assertTrue(r["synthetic"])
        self.assertFalse(r["publication_eligible"])

    def test_states_stay_distinct_and_have_no_invented_value(self):
        outputs = [normalize_field("text", s) for s in ("absent", "unknown", "empty", "not_applicable")]
        self.assertEqual([o["state"] for o in outputs], ["absent", "unknown", "empty", "not_applicable"])
        for o in outputs:
            self.assertIsNone(o["output"])
            self.assertIsNone(o["input"])

    def test_state_value_mismatch_rejected(self):
        for args in (("text", "present", None), ("text", "present", ""), ("text", "present", "   "),
                     ("text", "unknown", "x"), ("text", "empty", "x")):
            with self.subTest(args=args):
                with self.assertRaises(NormalizationError):
                    normalize_field(*args)

    def test_original_can_be_withheld_but_hash_is_kept(self):
        r = normalize_field("text", "present", "Name", retain_original=False)
        self.assertIsNone(r["input"])
        self.assertEqual(len(r["input_sha256"]), 64)

    def test_quantity_options_flow_through(self):
        r = normalize_field("quantity", "present", "1", {"unit": "GiB", "dimension": "information"})
        self.assertEqual(r["output"], "1073741824")
        self.assertEqual(r["interpretation"]["source_unit"], "GiB")

    def test_errors_do_not_echo_input(self):
        secret = "sk-secret-value-9999"
        with self.assertRaises(NormalizationError) as caught:
            normalize_field("decimal", "present", secret)
        self.assertNotIn(secret, str(caught.exception))

    def test_oversize_input_rejected(self):
        with self.assertRaises(NormalizationError):
            normalize_field("text", "present", "a" * 1000)


if __name__ == "__main__":
    unittest.main()
