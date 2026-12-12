"""Synthetic receipt tests: exact bytes, unavailable evidence and redaction."""
import copy
import hashlib
import json
import unittest

from src.evidence.receipts import ReceiptError, public_projection, validate_receipt, verify_receipt

PUBLIC = b"synthetic public reference page"
PROTECTED = b"RESTRICTED-SENTINEL-do-not-leak"
TRANSFORM = b'{"step":"synthetic-normalize"}'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def artifact(name, data, visibility, status="retained", until="2027-01-01", redact=False):
    retention = {"status": status, "redaction_required": redact}
    if status == "retained":
        retention["allowed_until"] = until
    return {"artifact_id": f"synthetic:{name}", "visibility": visibility, "sha256": sha(data),
            "size_bytes": len(data), "retention": retention}


def make_receipt(access="synthetic_local_fixture"):
    return {"schema_version": "0.1-draft", "synthetic": True, "receipt_id": "synthetic:receipt-1",
            "research_commit": "0123456789abcdef0123456789abcdef01234567", "access_path": access,
            "observation_ids": ["synthetic:obs-1", "synthetic:obs-2"],
            "artifacts": [artifact("public-ref", PUBLIC, "public_reference"),
                          artifact("protected-raw", PROTECTED, "protected", redact=True),
                          artifact("transform-1", TRANSFORM, "transformation_receipt")]}


SUPPLIED = {"synthetic:public-ref": PUBLIC, "synthetic:protected-raw": PROTECTED,
            "synthetic:transform-1": TRANSFORM}


class VerifyTests(unittest.TestCase):
    def test_packet_reconstructs_from_manifest_and_exact_bytes(self):
        r = verify_receipt(make_receipt(), SUPPLIED, "2026-12-01")
        self.assertTrue(r["complete"])
        self.assertEqual(set(r["artifacts"].values()), {"verified"})
        self.assertFalse(r["publication_eligible"])
        self.assertFalse(r["rights_cleared"])

    def test_one_changed_byte_fails(self):
        bad = dict(SUPPLIED, **{"synthetic:public-ref": PUBLIC[:-1] + b"X"})
        r = verify_receipt(make_receipt(), bad, "2026-12-01")
        self.assertEqual(r["artifacts"]["synthetic:public-ref"], "hash_mismatch")
        self.assertFalse(r["complete"])

    def test_size_mismatch_and_missing_are_reported_not_filled(self):
        supplied = dict(SUPPLIED, **{"synthetic:transform-1": TRANSFORM + b" "})
        del supplied["synthetic:public-ref"]
        r = verify_receipt(make_receipt(), supplied, "2026-12-01")
        self.assertEqual(r["artifacts"]["synthetic:transform-1"], "size_mismatch")
        self.assertEqual(r["artifacts"]["synthetic:public-ref"], "not_supplied")

    def test_expired_evidence_is_marked_even_if_bytes_match(self):
        r = verify_receipt(make_receipt(), SUPPLIED, "2027-01-02")
        self.assertEqual(set(r["artifacts"].values()), {"expired"})
        self.assertFalse(r["complete"])

    def test_retention_deadline_is_inclusive_on_a_leap_day(self):
        receipt = make_receipt()
        for item in receipt["artifacts"]:
            item["retention"]["allowed_until"] = "2028-02-29"
        self.assertTrue(verify_receipt(receipt, SUPPLIED, "2028-02-29")["complete"])
        next_day = verify_receipt(receipt, SUPPLIED, "2028-03-01")
        self.assertEqual(set(next_day["artifacts"].values()), {"expired"})

    def test_as_of_requires_a_canonical_calendar_date(self):
        for as_of in ("2026-02-30", "2027-02-29", "0000-01-01", "2028-02-29\n"):
            with self.subTest(as_of=as_of), self.assertRaises(ReceiptError):
                verify_receipt(make_receipt(), SUPPLIED, as_of)

    def test_unavailable_and_not_retained_stay_unverified(self):
        rc = make_receipt()
        rc["artifacts"][0] = artifact("public-ref", PUBLIC, "public_reference", status="unavailable")
        rc["artifacts"][2] = artifact("transform-1", TRANSFORM, "transformation_receipt", status="not_retained")
        r = verify_receipt(rc, SUPPLIED, "2026-12-01")
        self.assertEqual(r["artifacts"]["synthetic:public-ref"], "unavailable")
        self.assertEqual(r["artifacts"]["synthetic:transform-1"], "not_retained")
        self.assertFalse(r["complete"])

    def test_bad_inputs_rejected(self):
        rc = make_receipt()
        for supplied, as_of in (({"synthetic:other": b"x"}, "2026-12-01"),
                                ({"synthetic:public-ref": "text"}, "2026-12-01"),
                                (SUPPLIED, "12/01/2026")):
            with self.subTest(as_of=as_of), self.assertRaises(ReceiptError):
                verify_receipt(rc, supplied, as_of)

    def test_result_never_contains_content(self):
        r = json.dumps(verify_receipt(make_receipt(), SUPPLIED, "2026-12-01"))
        self.assertNotIn("RESTRICTED-SENTINEL", r)


class ValidationTests(unittest.TestCase):
    def test_commit_must_be_full_hex(self):
        for bad in ("main", "0123456", "G" * 40, "0123456789abcdef0123456789abcdef0123456\n"):
            rc = make_receipt()
            rc["research_commit"] = bad
            with self.subTest(bad=bad), self.assertRaises(ReceiptError):
                validate_receipt(rc)

    def test_unknown_fields_and_inline_content_rejected(self):
        rc = make_receipt()
        rc["artifacts"][1]["content"] = PROTECTED.decode()
        with self.assertRaises(ReceiptError):
            validate_receipt(rc)

    def test_free_text_urls_and_secrets_cannot_be_carried(self):
        for field, text in (("extra_note", "person@example.com"), ("extra_note", "Bearer abcdefgh12345678")):
            rc = make_receipt()
            rc[field] = text
            with self.subTest(text=text), self.assertRaises(ReceiptError):
                validate_receipt(rc)
        for text in ("https://user:pw@host/x", "x?token=abc", "-----BEGIN PRIVATE KEY-----", "a@b.co"):
            rc = make_receipt()
            rc["observation_ids"] = [text]
            with self.subTest(text=text), self.assertRaises(ReceiptError):
                validate_receipt(rc)

    def test_retention_rules(self):
        rc = make_receipt()
        del rc["artifacts"][0]["retention"]["allowed_until"]
        with self.assertRaises(ReceiptError):
            validate_receipt(rc)
        rc = make_receipt()
        rc["artifacts"][1]["retention"] = {"status": "expired", "allowed_until": "2026-01-01",
                                           "redaction_required": True}
        with self.assertRaises(ReceiptError):
            validate_receipt(rc)

    def test_retention_deadline_requires_a_calendar_date(self):
        for allowed_until in ("2026-02-30", "2027-02-29", "0000-01-01"):
            receipt = make_receipt()
            receipt["artifacts"][0]["retention"]["allowed_until"] = allowed_until
            with self.subTest(allowed_until=allowed_until), self.assertRaises(ReceiptError):
                validate_receipt(receipt)

    def test_duplicate_artifact_rejected(self):
        rc = make_receipt()
        rc["artifacts"].append(copy.deepcopy(rc["artifacts"][0]))
        with self.assertRaises(ReceiptError):
            validate_receipt(rc)

    def test_unknown_access_path_fails_closed_for_retained_protected(self):
        for path in ("unknown", "none"):
            with self.subTest(path=path), self.assertRaises(ReceiptError):
                validate_receipt(make_receipt(access=path))
        rc = make_receipt(access="unknown")
        rc["artifacts"][1] = artifact("protected-raw", PROTECTED, "protected", status="not_retained")
        validate_receipt(rc)

    def test_error_text_has_no_submitted_value(self):
        rc = make_receipt()
        rc["receipt_id"] = "unique-token-55"
        with self.assertRaises(ReceiptError) as caught:
            validate_receipt(rc)
        self.assertNotIn("unique-token-55", str(caught.exception))


class PublicProjectionTests(unittest.TestCase):
    def test_protected_hash_and_size_are_withheld(self):
        p = public_projection(make_receipt())
        protected = next(a for a in p["artifacts"] if a["visibility"] == "protected")
        self.assertEqual(set(protected), {"artifact_id", "visibility", "retention_status"})
        public = next(a for a in p["artifacts"] if a["visibility"] == "public_reference")
        self.assertEqual(public["sha256"], sha(PUBLIC))

    def test_redaction_flag_withholds_hash_and_size_for_other_visibilities(self):
        for visibility in ("public_reference", "transformation_receipt"):
            with self.subTest(visibility=visibility):
                receipt = make_receipt()
                flagged = next(a for a in receipt["artifacts"] if a["visibility"] == visibility)
                flagged["retention"]["redaction_required"] = True
                projection = public_projection(receipt)
                projected = next(a for a in projection["artifacts"] if a["visibility"] == visibility)
                self.assertEqual(set(projected), {"artifact_id", "visibility", "retention_status"})

    def test_projection_has_commit_observations_and_path_but_no_content(self):
        p = public_projection(make_receipt())
        text = json.dumps(p)
        self.assertEqual(p["research_commit"], "0123456789abcdef0123456789abcdef01234567")
        self.assertEqual(p["observation_ids"], ["synthetic:obs-1", "synthetic:obs-2"])
        self.assertEqual(p["access_path"], "synthetic_local_fixture")
        self.assertNotIn("RESTRICTED-SENTINEL", text)
        self.assertNotIn(sha(PROTECTED), text)
        self.assertFalse(p["publication_eligible"])

    def test_projection_rejects_invalid_receipt(self):
        rc = make_receipt()
        rc["synthetic"] = False
        with self.assertRaises(ReceiptError):
            public_projection(rc)


if __name__ == "__main__":
    unittest.main()
