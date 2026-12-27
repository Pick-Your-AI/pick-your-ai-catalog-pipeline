"""Offline positive and negative tests for synthetic research packet intake."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(ROOT))
from src.intake.research_packet import receive  # noqa: E402


def packet():
    return json.loads((FIXTURE_DIR / "packet.json").read_bytes())


def raw(value):
    return json.dumps(value).encode()


class IntakeTests(unittest.TestCase):
    def test_synthetic_example_matches_metadata_and_full_receipt(self):
        submitted = (FIXTURE_DIR / "packet.json").read_bytes()
        metadata = (FIXTURE_DIR / "source-metadata.json").read_bytes()
        self.assertEqual(json.loads(submitted)["source"]["files"], [{
            "path": "source-metadata.json",
            "sha256": hashlib.sha256(metadata).hexdigest(),
            "size_bytes": len(metadata),
        }])
        expected = json.loads((FIXTURE_DIR / "queued-receipt.json").read_bytes())
        self.assertEqual(receive(submitted, {}), expected)

    def test_accepts_only_to_review_queue_and_never_clears_rights(self):
        r = receive(raw(packet()), {})
        self.assertEqual(r["status"], "queued_for_review")
        self.assertIs(r["rights_cleared"], False)
        self.assertIs(r["review_complete"], False)

    def test_duplicate_keeps_original_identity_and_is_deterministic(self):
        seen = {}
        first = receive(raw(packet()), seen)
        again = receive(raw(packet()), seen)
        self.assertEqual(again["status"], "duplicate")
        self.assertEqual(again["original_submission_id"], "urn:pya:synthetic:submission:one")
        self.assertEqual(first["packet_sha256"], again["packet_sha256"])
        self.assertEqual(len(seen), 1)

    def test_missing_fields_and_authority_are_actionable(self):
        p = packet()
        del p["submitter"]
        p["source_use_ref"] = None
        r = receive(raw(p), {})
        self.assertEqual(r["status"], "rejected")
        self.assertIn("missing_field:submitter", r["errors"])
        self.assertIn("missing_authority:source_use_ref", r["errors"])

    def test_missing_authority_does_not_hide_nested_provenance_errors(self):
        submitted = packet()
        del submitted["source_use_ref"]
        del submitted["intended_use"]
        del submitted["source"]["commit"]
        del submitted["source"]["files"][0]["sha256"]
        del submitted["submitter"]["authority_id"]
        seen = {}
        outcome = receive(raw(submitted), seen)
        self.assertEqual(outcome["status"], "rejected")
        self.assertEqual(outcome["errors"], [
            "missing_authority:source_use_ref",
            "missing_field:intended_use",
            "missing_field:source.commit",
            "missing_field:source.files.0.sha256",
            "missing_field:submitter.authority_id",
        ])
        self.assertEqual(seen, {})

    def test_unknown_key_keeps_its_specific_code_with_missing_commit(self):
        submitted = packet()
        submitted["note"] = "Synthetic draft"
        del submitted["source"]["commit"]
        outcome = receive(raw(submitted), {})
        self.assertEqual(outcome["errors"], ["missing_field:source.commit", "unknown_field"])

    def test_missing_provenance_fields_are_rejected_with_fixed_codes(self):
        cases = (
            (("submission_id",), "missing_field:submission_id"),
            (("submitter", "authority_id"), "missing_field:submitter.authority_id"),
            (("submitter", "claimed_role"), "missing_field:submitter.claimed_role"),
            (("source",), "missing_field:source"),
            (("source", "repository"), "missing_field:source.repository"),
            (("source", "commit"), "missing_field:source.commit"),
            (("source", "files"), "missing_field:source.files"),
            (("source", "files", 0, "path"), "missing_field:source.files.0.path"),
            (("source", "files", 0, "sha256"), "missing_field:source.files.0.sha256"),
            (("source", "files", 0, "size_bytes"), "missing_field:source.files.0.size_bytes"),
            (("intended_use",), "missing_field:intended_use"),
            (("source_use_ref",), "missing_authority:source_use_ref"),
            (("evidence_limitations",), "missing_field:evidence_limitations"),
        )
        for path, code in cases:
            with self.subTest(path=path):
                submitted = packet()
                container = submitted
                for part in path[:-1]:
                    container = container[part]
                del container[path[-1]]
                seen = {}
                outcome = receive(raw(submitted), seen)
                self.assertEqual(outcome["status"], "rejected")
                self.assertEqual(outcome["errors"], [code])
                self.assertEqual(seen, {})

    def test_provenance_digests_require_exact_text(self):
        p = packet()
        p["source"]["commit"] += "\n"
        self.assertEqual(receive(raw(p), {})["errors"], ["invalid_schema"])

        p = packet()
        p["source"]["files"][0]["sha256"] += "\n"
        self.assertEqual(receive(raw(p), {})["errors"], ["invalid_schema"])

    def test_forged_clearance_and_unknown_fields_rejected(self):
        for key, code in (("rights_cleared", "forged_clearance"), ("review_receipt", "forged_clearance"),
                          ("approved_by", "forged_clearance"), ("note", "unknown_field")):
            p = packet()
            p[key] = True
            self.assertIn(code, receive(raw(p), {})["errors"], key)

    def test_unsafe_paths_rejected(self):
        for bad in ("../x", "/etc/passwd", "a//b", "a\\b", "nul.txt", "a/./b", "x\u0000y", ".hidden/..", "C:/x", "a.", "dir./x"):
            p = packet()
            p["source"]["files"][0]["path"] = bad
            r = receive(raw(p), {})
            self.assertEqual(r["status"], "rejected", bad)

    def test_paths_that_cannot_exist_together_are_rejected(self):
        def submit(names, seen):
            p = packet()
            p["source"]["files"] = [{"path": n, "sha256": "c" * 64, "size_bytes": 1} for n in names]
            return receive(raw(p), seen)

        for names in (("a.json", "a.json"), ("A.json", "a.json"), ("Docs/a.json", "docs/a.json"),
                      ("docs/spec", "docs/spec/a.json"), ("docs/spec/a.json", "docs/spec"),
                      ("Docs/Spec", "docs/spec/a.json")):
            with self.subTest(names=names):
                seen = {}
                r = submit(names, seen)
                self.assertEqual((r["status"], r["errors"]), ("rejected", ["duplicate_path"]))
                self.assertEqual(seen, {})
        # Similar names that can all be written to one folder stay accepted.
        similar = ("docs/spec", "docs/spec.json", "docs/spec-2/a.json", "Docs/a.json", "spec")
        self.assertEqual(submit(similar, {})["status"], "queued_for_review")

    def test_size_schema_and_json_limits(self):
        p = packet()
        p["source"]["files"] = [{"path": f"f{i}.json", "sha256": "c" * 64, "size_bytes": 1048576} for i in range(5)]
        self.assertIn("oversized_archive", receive(raw(p), {})["errors"])
        p = packet(); p["schema_version"] = "other"
        self.assertIn("invalid_schema", receive(raw(p), {})["errors"])
        p = packet(); p["synthetic"] = False
        self.assertEqual(receive(raw(p), {})["status"], "rejected")
        for bad in (b"", b"[]", b"{", b'{"a":1,"a":2}', b"x" * 70000, "text"):
            self.assertEqual(receive(bad, {})["status"], "rejected")

    def test_links_in_submission_never_trigger_network_use(self):
        p = packet()
        p["source"]["repository"] = "https://example.invalid/synthetic-research"
        p["evidence_limitations"] = "See https://example.invalid/never-fetched"
        with patch.object(socket, "socket", side_effect=AssertionError("network used")), \
                patch.object(socket, "create_connection", side_effect=AssertionError("network used")):
            self.assertEqual(receive(raw(p), {})["status"], "queued_for_review")
        p["source"]["repository"] = "https://real.example.com/x"
        self.assertEqual(receive(raw(p), {})["status"], "rejected")

    def test_receipt_never_echoes_submitted_text(self):
        p = packet(); p["evil-<script>"] = 1
        self.assertNotIn("script", json.dumps(receive(raw(p), {})))

    def test_queued_receipt_never_echoes_evidence_limitations(self):
        p = packet()
        p["evidence_limitations"] = "<script>alert(1)</script> https://evil.example/x"
        r = receive(raw(p), {})
        self.assertEqual(r["status"], "queued_for_review")
        self.assertNotIn("evidence_limitations", r)
        text = json.dumps(r)
        for bad in ("<script>", "script", "alert", "https://", "evil.example"):
            self.assertNotIn(bad, text)


if __name__ == "__main__":
    unittest.main()
