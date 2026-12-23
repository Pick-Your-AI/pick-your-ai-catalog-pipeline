"""Tests for offline synthetic durable metadata and artifact storage (CP-14.01)."""
from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from src.storage import (
    TIER_PUBLIC,
    TIER_RESTRICTED,
    StorageError,
    SyntheticCatalogStore,
)


class SyntheticCatalogStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = SyntheticCatalogStore(Path(self.tmp.name) / "store")

    def test_stage_commit_read_and_handoff_receipt(self):
        payload = b'{"synthetic":true,"id":"urn:pya:synthetic:model:demo"}\n'
        digest = hashlib.sha256(payload).hexdigest()

        staged = self.store.stage_artifact(
            "urn:pya:synthetic:artifact:demo",
            "rev-1",
            TIER_PUBLIC,
            payload,
            synthetic=True,
        )
        self.assertEqual(staged["state"], "staged")
        self.assertEqual(staged["sha256"], digest)

        # Cannot bind handoff receipt before commit
        with self.assertRaises(StorageError):
            self.store.record_handoff_receipt(
                "urn:pya:synthetic:receipt:1",
                "urn:pya:synthetic:artifact:demo",
                "rev-1",
                digest,
                "urn:pya:synthetic:consumer:website",
            )

        committed = self.store.commit_staging("urn:pya:synthetic:artifact:demo", "rev-1")
        self.assertEqual(committed["state"], "committed")

        meta = self.store.verify_metadata_snapshot(
            "urn:pya:synthetic:artifact:demo", "rev-1", principal_role="delivery"
        )
        self.assertFalse(meta["content_verified"])
        self.assertEqual(meta["sha256"], digest)

        read_back = self.store.read_committed(
            "urn:pya:synthetic:artifact:demo", "rev-1", principal_role="delivery"
        )
        self.assertEqual(read_back, payload)

        receipt = self.store.record_handoff_receipt(
            "urn:pya:synthetic:receipt:1",
            "urn:pya:synthetic:artifact:demo",
            "rev-1",
            digest,
            "urn:pya:synthetic:consumer:website",
        )
        self.assertTrue(receipt["synthetic"])
        self.assertFalse(receipt["publication_eligible"])

    def test_restricted_tier_denies_delivery_and_operator_roles(self):
        secret_obs = b"restricted synthetic observation"
        self.store.stage_artifact(
            "urn:pya:synthetic:obs:1",
            "r1",
            TIER_RESTRICTED,
            secret_obs,
            synthetic=True,
        )
        self.store.commit_staging("urn:pya:synthetic:obs:1", "r1")

        for role in ("delivery", "operator", "unknown_role"):
            with self.assertRaises(StorageError) as ctx:
                self.store.read_committed("urn:pya:synthetic:obs:1", "r1", principal_role=role)
            self.assertEqual(str(ctx.exception), "access denied")
            with self.assertRaises(StorageError):
                self.store.verify_metadata_snapshot("urn:pya:synthetic:obs:1", "r1", principal_role=role)

        self.assertEqual(
            self.store.read_committed("urn:pya:synthetic:obs:1", "r1", principal_role="reviewer"),
            secret_obs,
        )

    def test_abort_staging_leaves_committed_revision_intact(self):
        v1 = b"committed-v1"
        self.store.stage_artifact("urn:pya:synthetic:art:x", "v1", TIER_PUBLIC, v1, synthetic=True)
        self.store.commit_staging("urn:pya:synthetic:art:x", "v1")

        v2 = b"staged-v2"
        self.store.stage_artifact("urn:pya:synthetic:art:x", "v2", TIER_PUBLIC, v2, synthetic=True)
        aborted = self.store.abort_staging("urn:pya:synthetic:art:x", "v2")
        self.assertEqual(aborted["state"], "aborted")

        self.assertEqual(
            self.store.read_committed("urn:pya:synthetic:art:x", "v1", principal_role="delivery"),
            v1,
        )
        with self.assertRaises(StorageError):
            self.store.read_committed("urn:pya:synthetic:art:x", "v2", principal_role="delivery")

    def test_duplicate_revision_and_corrupted_bytes_fail_closed(self):
        data = b"exact-bytes"
        digest = hashlib.sha256(data).hexdigest()
        self.store.stage_artifact("urn:pya:synthetic:art:dup", "v1", TIER_PUBLIC, data, synthetic=True)
        with self.assertRaises(StorageError):
            self.store.stage_artifact("urn:pya:synthetic:art:dup", "v1", TIER_PUBLIC, data, synthetic=True)

        self.store.commit_staging("urn:pya:synthetic:art:dup", "v1")

        # Corrupt committed blob on disk
        blob = self.store.committed_dir / TIER_PUBLIC / f"{digest}.bin"
        blob.write_bytes(b"tampered!!!")
        with self.assertRaises(StorageError) as ctx:
            self.store.read_committed("urn:pya:synthetic:art:dup", "v1", principal_role="delivery")
        self.assertEqual(str(ctx.exception), "committed integrity mismatch")

    def test_rejects_non_synthetic_bad_ids_and_handoff_digest_mismatch(self):
        with self.assertRaises(StorageError):
            self.store.stage_artifact("urn:pya:synthetic:a", "v1", TIER_PUBLIC, b"x", synthetic=False)
        with self.assertRaises(StorageError) as ctx:
            self.store.stage_artifact("bad-untrusted-id-echo-check", "v1", TIER_PUBLIC, b"x", synthetic=True)
        self.assertNotIn("bad-untrusted-id-echo-check", str(ctx.exception))

        self.store.stage_artifact("urn:pya:synthetic:art:h", "v1", TIER_PUBLIC, b"ok", synthetic=True)
        self.store.commit_staging("urn:pya:synthetic:art:h", "v1")
        with self.assertRaises(StorageError):
            self.store.record_handoff_receipt(
                "urn:pya:synthetic:rcpt:bad",
                "urn:pya:synthetic:art:h",
                "v1",
                "0" * 64,
                "urn:pya:synthetic:consumer:web",
            )


if __name__ == "__main__":
    unittest.main()
