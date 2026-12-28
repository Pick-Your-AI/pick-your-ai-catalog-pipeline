"""Tests for offline supply-chain and synthetic release-integrity checks (CP-13.03)."""
from __future__ import annotations

import hashlib
from pathlib import Path
import unittest

from src.security.supply_chain import (
    SupplyChainError,
    evaluate_key_compromise_drill,
    verify_dependency_pins,
    verify_release_provenance,
    verify_workflow_action_pins,
)

ROOT = Path(__file__).resolve().parents[3]


class SupplyChainTests(unittest.TestCase):
    def test_repo_requirements_and_workflows_are_pinned(self):
        reqs = (ROOT / "requirements-validation.txt").read_text(encoding="utf-8")
        pinned = verify_dependency_pins(reqs)
        self.assertGreaterEqual(len(pinned), 5)

        for wf in ("validate.yml", "security.yml"):
            text = (ROOT / ".github/workflows" / wf).read_text(encoding="utf-8")
            actions = verify_workflow_action_pins(text)
            self.assertGreaterEqual(len(actions), 2)

    def test_rejects_unpinned_dependencies_and_mutable_action_tags(self):
        with self.assertRaises(SupplyChainError):
            verify_dependency_pins("jsonschema>=4.23.0\n")
        with self.assertRaises(SupplyChainError):
            verify_dependency_pins("git+https://example.invalid/pkg.git\n")
        with self.assertRaises(SupplyChainError):
            verify_dependency_pins("jsonschema==4.23.0\n", expected_hashes={"jsonschema": "bad"})
        with self.assertRaises(SupplyChainError):
            verify_workflow_action_pins("steps:\n  - uses: actions/checkout@v4\n")

    def test_provenance_and_compromise_drill_fail_closed(self):
        artifact = b'{"synthetic":true,"snapshot":"s1"}\n'
        sha = hashlib.sha256(artifact).hexdigest()
        keys = [
            {"key_id": "urn:pya:synthetic:key:k1", "state": "active"},
            {"key_id": "urn:pya:synthetic:key:k2", "state": "compromised"},
        ]
        prov = {
            "synthetic": True,
            "production_eligible": False,
            "release_id": "urn:pya:synthetic:release:r1",
            "builder_id": "urn:pya:synthetic:actor:builder",
            "signer_id": "urn:pya:synthetic:actor:signer",
            "reviewer_id": "urn:pya:synthetic:actor:reviewer",
            "key_id": "urn:pya:synthetic:key:k1",
            "artifact_sha256": sha,
        }
        res = verify_release_provenance(prov, artifact, keys)
        self.assertTrue(res["verified"])

        # Same builder and signer fails separation of duties
        bad_sod = {**prov, "signer_id": prov["builder_id"]}
        with self.assertRaises(SupplyChainError):
            verify_release_provenance(bad_sod, artifact, keys)

        # Tampered artifact fails
        with self.assertRaises(SupplyChainError):
            verify_release_provenance(prov, b"tampered", keys)

        # Compromised key fails and flags release in drill
        bad_key_prov = {**prov, "release_id": "urn:pya:synthetic:release:r2", "key_id": "urn:pya:synthetic:key:k2"}
        with self.assertRaises(SupplyChainError):
            verify_release_provenance(bad_key_prov, artifact, keys)

        # Real key material in registry is forbidden
        with self.assertRaises(SupplyChainError):
            verify_release_provenance(prov, artifact, [{"key_id": "urn:pya:synthetic:key:k1", "state": "active", "private_key": "nope"}])

        drill = evaluate_key_compromise_drill(keys, [prov, bad_key_prov])
        self.assertEqual(drill["invalidated_releases"], ["urn:pya:synthetic:release:r2"])
        self.assertEqual(drill["retained_releases"], ["urn:pya:synthetic:release:r1"])
        self.assertTrue(drill["re_signing_required"])


if __name__ == "__main__":
    unittest.main()
