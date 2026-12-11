"""Offline positive and negative tests for synthetic research packet intake."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from src.intake.research_packet import receive  # noqa: E402


def packet():
    return {
        "schema_version": "manual-submission-draft-0.1.0", "synthetic": True,
        "submission_id": "urn:pya:synthetic:submission:one",
        "submitter": {"authority_id": "urn:pya:synthetic:authority:one", "claimed_role": "researcher"},
        "source": {"repository": "https://example.invalid/synthetic-research", "commit": "a" * 40,
                   "files": [{"path": "notes/metadata.json", "sha256": "b" * 64, "size_bytes": 120}]},
        "intended_use": "internal_review", "source_use_ref": "urn:pya:synthetic:rights:fictional-lab:1",
        "evidence_limitations": "Synthetic. Source checked only; not independently reproduced.",
        "metadata_only": True}


def raw(value):
    return json.dumps(value).encode()


class IntakeTests(unittest.TestCase):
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

    def test_forged_clearance_and_unknown_fields_rejected(self):
        for key, code in (("rights_cleared", "forged_clearance"), ("review_receipt", "forged_clearance"),
                          ("approved_by", "forged_clearance"), ("note", "unknown_field")):
            p = packet()
            p[key] = True
            self.assertIn(code, receive(raw(p), {})["errors"], key)

    def test_unsafe_paths_rejected(self):
        for bad in ("../x", "/etc/passwd", "a//b", "a\\b", "nul.txt", "a/./b", "x\u0000y", ".hidden/..", "C:/x"):
            p = packet()
            p["source"]["files"][0]["path"] = bad
            r = receive(raw(p), {})
            self.assertEqual(r["status"], "rejected", bad)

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
