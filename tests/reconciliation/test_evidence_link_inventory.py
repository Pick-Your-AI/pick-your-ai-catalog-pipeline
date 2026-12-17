"""Executable fictional examples for the #192 inventory; no transport or rights gate."""
import copy
import re
import unittest
from datetime import datetime, timezone


_ID = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,140}")
_URL = re.compile(r"https://example\.invalid/[A-Za-z0-9._~/-]{1,170}(?:#[A-Za-z0-9._~-]{1,64})?")
_REVISION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_FIELDS = {"source_id", "material_id", "record_id", "url", "source_revision", "observed_at"}
_RESULTS = {"reachable", "moved", "denied", "rate_limited", "timeout", "absent", "policy_hold"}


def fixture_enrollment(batch_enabled, source_enabled, permission, classification):
    """Illustrate precedence, never authorize a real collection operation."""
    if classification != "synthetic":
        return "excluded_non_fixture"
    if type(batch_enabled) is not bool or (source_enabled is not None and type(source_enabled) is not bool):
        return "policy_hold"
    if permission != "permit" or source_enabled is False:
        return "policy_hold"
    if source_enabled is not True and batch_enabled is not True:
        return "policy_hold"
    return "fixture_only"


def _matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _timestamp(value):
    if not _matches(_TIME, value):
        raise ValueError("invalid fixture timestamp")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError("invalid fixture timestamp") from None


def fixture_receipt(observation_id, references, checked_at, result):
    """Copy validated fictional references without rewriting historical fields."""
    if not _matches(_ID, observation_id) or type(result) is not str or result not in _RESULTS:
        raise ValueError("invalid fixture")
    checked = _timestamp(checked_at)
    if type(references) is not list or not 1 <= len(references) <= 1000:
        raise ValueError("invalid fixture references")
    for ref in references:
        if type(ref) is not dict or any(type(k) is not str for k in ref) or set(ref) != _FIELDS:
            raise ValueError("invalid fixture reference fields")
        if not all(_matches(_ID, ref[k]) for k in ("source_id", "material_id", "record_id")):
            raise ValueError("invalid fixture identity")
        if not _matches(_URL, ref["url"]) or not _matches(_REVISION, ref["source_revision"]):
            raise ValueError("invalid fixture locator or revision")
        if _timestamp(ref["observed_at"]) > checked:
            raise ValueError("check precedes historical observation")
    if (len({r["source_id"] for r in references}) != 1
            or len({r["material_id"] for r in references}) != 1
            or len({r["url"].split("#", 1)[0] for r in references}) != 1
            or len({r["record_id"] for r in references}) != len(references)):
        raise ValueError("incompatible fixture references")
    return {"synthetic": True, "publication_eligible": False, "observation_id": observation_id,
            "checked_at": checked_at, "result": result,
            "record_ids": [r["record_id"] for r in references],
            "references": copy.deepcopy(references)}


class EvidenceLinkInventoryTests(unittest.TestCase):
    def setUp(self):
        self.refs = [{"source_id": "urn:pya:synthetic:source", "material_id": "urn:pya:synthetic:material",
                      "record_id": "urn:pya:synthetic:one", "url": "https://example.invalid/doc#one",
                      "source_revision": "v1", "observed_at": "2020-01-01T00:00:00Z"},
                     {"source_id": "urn:pya:synthetic:source", "material_id": "urn:pya:synthetic:material",
                      "record_id": "urn:pya:synthetic:two", "url": "https://example.invalid/doc#two",
                      "source_revision": "v2", "observed_at": "2021-01-01T00:00:00Z"}]
        self.observation_id = "urn:pya:synthetic:check-1"
        self.checked_at = "2026-01-01T00:00:00Z"

    def receipt(self, refs=None, **overrides):
        return fixture_receipt(overrides.get("observation_id", self.observation_id),
                               self.refs if refs is None else refs,
                               overrides.get("checked_at", self.checked_at),
                               overrides.get("result", "reachable"))

    def test_default_deny_and_no_real_enrollment(self):
        for permission in (None, "unknown", "deny", "conditional", "revoked"):
            self.assertEqual(fixture_enrollment(True, None, permission, "synthetic"), "policy_hold")
        self.assertEqual(fixture_enrollment(True, True, "permit", "private"), "excluded_non_fixture")
        self.assertEqual(fixture_enrollment(False, None, "permit", "synthetic"), "policy_hold")
        self.assertEqual(fixture_enrollment(False, True, "permit", "synthetic"), "fixture_only")

    def test_source_hold_and_invalid_settings_fail_closed(self):
        self.assertEqual(fixture_enrollment(True, False, "permit", "synthetic"), "policy_hold")
        self.assertEqual(fixture_enrollment(True, True, "unknown", "synthetic"), "policy_hold")
        for invalid in ("enabled", 1, 0, [], {}):
            self.assertEqual(fixture_enrollment(True, invalid, "permit", "synthetic"), "policy_hold")
        self.assertEqual(fixture_enrollment("enabled", None, "permit", "synthetic"), "policy_hold")

    def test_shared_observation_preserves_changed_historical_evidence(self):
        # Same target, changed revision and historical observation; neither is rewritten by a later check.
        original = copy.deepcopy(self.refs)
        receipt = self.receipt()
        self.assertEqual(receipt["observation_id"], self.observation_id)
        self.assertEqual(receipt["references"], original)
        self.assertEqual(receipt["record_ids"], [r["record_id"] for r in original])
        self.assertFalse(receipt["publication_eligible"])
        self.refs[0]["source_revision"] = "changed"
        self.assertEqual(receipt["references"], original)
        self.assertGreater(receipt["checked_at"], original[1]["observed_at"])

    def test_missing_or_extra_reference_fields_rejected(self):
        for field in _FIELDS:
            refs = copy.deepcopy(self.refs)
            del refs[0][field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.receipt(refs)
        refs = copy.deepcopy(self.refs)
        refs[0]["secret"] = "fictional-secret"
        with self.assertRaises(ValueError):
            self.receipt(refs)
        for field in ("source_revision", "observed_at", "url"):
            refs = copy.deepcopy(self.refs)
            refs[0][field] = ""
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.receipt(refs)

    def test_invalid_identifiers_timestamps_and_backdating_rejected(self):
        for value in ("", "urn:pya:real:check", None):
            with self.subTest(observation_id=value), self.assertRaises(ValueError):
                self.receipt(observation_id=value)
        for value in ("not-a-date", "2026-02-30T00:00:00Z", "2026-01-01", "2020-12-31T23:59:59Z"):
            with self.subTest(checked_at=value), self.assertRaises(ValueError):
                self.receipt(checked_at=value)
        refs = copy.deepcopy(self.refs)
        refs[0]["observed_at"] = "2020-02-30T00:00:00Z"
        with self.assertRaises(ValueError):
            self.receipt(refs)

    def test_protected_or_nonfictional_urls_rejected(self):
        for url in ("https://example.invalid/doc?token=fictional-signed", "https://user:pass@example.invalid/doc",
                    "https://example.com/doc", "https://example.invalid/doc#secret?token=x"):
            refs = copy.deepcopy(self.refs)
            refs[0]["url"] = url
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.receipt(refs)

    def test_incompatible_or_invalid_receipts_rejected(self):
        with self.assertRaises(ValueError):
            self.receipt([])
        for field, value in (("source_id", "urn:pya:synthetic:other"),
                             ("material_id", "urn:pya:synthetic:other"),
                             ("url", "https://example.invalid/other"),
                             ("record_id", self.refs[0]["record_id"])):
            refs = copy.deepcopy(self.refs)
            refs[1][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.receipt(refs)
        with self.assertRaises(ValueError):
            self.receipt(result="verified_claim")
