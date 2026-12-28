"""Offline, synthetic-only durable metadata and artifact staging store (CP-14.01 draft).

This module provides a bounded local SQLite metadata ledger and content-addressed
staging/committed artifact store for synthetic fixtures only. It preserves exact
SHA-256 byte hashes across staging, handoff receipts, and committed reads, keeps
restricted observations separate from public artifacts, and exposes distinct
metadata-only vs full-byte verification APIs.

It is NOT a deployed database, cloud object store, backup custodian, or rights
authorizer (see decision D-012 / D-015).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

_SYNTHETIC_ID = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]*\Z")
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_REVISION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
MAX_PAYLOAD_BYTES = 1_048_576

TIER_RESTRICTED = "restricted_observation"
TIER_PUBLIC = "public_artifact"
VALID_TIERS = frozenset({TIER_RESTRICTED, TIER_PUBLIC})

ROLE_ALLOWED_TIERS = {
    "reviewer": frozenset({TIER_RESTRICTED, TIER_PUBLIC}),
    "delivery": frozenset({TIER_PUBLIC}),
    "operator": frozenset({TIER_PUBLIC}),
}


class StorageError(ValueError):
    """Fixed categorical error; never interpolates untrusted inputs or payloads."""


def _check_id(value: object) -> str:
    if type(value) is not str or len(value) > 256 or _SYNTHETIC_ID.fullmatch(value) is None:
        raise StorageError("invalid synthetic identity")
    return value


def _check_revision(value: object) -> str:
    if type(value) is not str or _REVISION_RE.fullmatch(value) is None:
        raise StorageError("invalid revision")
    return value


def _check_sha256(value: object) -> str:
    if type(value) is not str or _SHA256_RE.fullmatch(value) is None:
        raise StorageError("invalid sha256 digest")
    return value


def _check_tier(value: object) -> str:
    if type(value) is not str or value not in VALID_TIERS:
        raise StorageError("invalid storage tier")
    return value


def _check_role_for_tier(role: object, tier: str) -> None:
    if type(role) is not str or role not in ROLE_ALLOWED_TIERS:
        raise StorageError("access denied")
    if tier not in ROLE_ALLOWED_TIERS[role]:
        raise StorageError("access denied")


class SyntheticCatalogStore:
    """Transactional local staging and committed artifact store for synthetic data."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self.db_path = self.root / "metadata.sqlite3"
        self.staging_dir = self.root / "staging"
        self.committed_dir = self.root / "committed"
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.committed_dir.mkdir(parents=True, exist_ok=True)
        for tier in VALID_TIERS:
            (self.staging_dir / tier).mkdir(exist_ok=True)
            (self.committed_dir / tier).mkdir(exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0, isolation_level=None)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS artifacts (
                    artifact_id TEXT NOT NULL,
                    revision TEXT NOT NULL,
                    tier TEXT NOT NULL CHECK (tier IN ('restricted_observation', 'public_artifact')),
                    state TEXT NOT NULL CHECK (state IN ('staged', 'committed', 'aborted')),
                    sha256 TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
                    blob_relpath TEXT NOT NULL,
                    synthetic INTEGER NOT NULL CHECK (synthetic = 1),
                    PRIMARY KEY (artifact_id, revision)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS handoff_receipts (
                    receipt_id TEXT PRIMARY KEY,
                    artifact_id TEXT NOT NULL,
                    revision TEXT NOT NULL,
                    artifact_sha256 TEXT NOT NULL,
                    consumer_id TEXT NOT NULL,
                    FOREIGN KEY (artifact_id, revision) REFERENCES artifacts(artifact_id, revision)
                )
                """
            )
            conn.execute("COMMIT")

    def _write_blob_atomic(self, dest: Path, data: bytes) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=".tmp_", suffix=".bin")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, dest)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def stage_artifact(
        self,
        artifact_id: str,
        revision: str,
        tier: str,
        payload: bytes,
        *,
        synthetic: bool = False,
    ) -> dict:
        """Stage a synthetic artifact atomically without making it committed."""
        if synthetic is not True:
            raise StorageError("synthetic flag required")
        aid = _check_id(artifact_id)
        rev = _check_revision(revision)
        tier_val = _check_tier(tier)
        if type(payload) is not bytes or len(payload) > MAX_PAYLOAD_BYTES:
            raise StorageError("invalid payload")
        digest = hashlib.sha256(payload).hexdigest()
        rel = f"{tier_val}/{digest}.bin"
        stage_path = self.staging_dir / rel
        self._write_blob_atomic(stage_path, payload)

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute(
                    "SELECT state FROM artifacts WHERE artifact_id = ? AND revision = ?",
                    (aid, rev),
                ).fetchone()
                if existing is not None:
                    raise StorageError("duplicate artifact revision")
                conn.execute(
                    """
                    INSERT INTO artifacts
                    (artifact_id, revision, tier, state, sha256, size_bytes, blob_relpath, synthetic)
                    VALUES (?, ?, ?, 'staged', ?, ?, ?, 1)
                    """,
                    (aid, rev, tier_val, digest, len(payload), rel),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return {
            "artifact_id": aid,
            "revision": rev,
            "tier": tier_val,
            "state": "staged",
            "sha256": digest,
            "size_bytes": len(payload),
            "synthetic": True,
        }

    def commit_staging(self, artifact_id: str, revision: str) -> dict:
        """Promote a staged artifact to committed after verifying staged byte hash."""
        aid = _check_id(artifact_id)
        rev = _check_revision(revision)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT tier, state, sha256, size_bytes, blob_relpath FROM artifacts WHERE artifact_id = ? AND revision = ?",
                    (aid, rev),
                ).fetchone()
                if row is None or row[1] != "staged":
                    raise StorageError("artifact not staged")
                tier, _, expected_sha, expected_size, rel = row
                stage_path = self.staging_dir / rel
                if not stage_path.is_file():
                    raise StorageError("staged bytes missing")
                raw = stage_path.read_bytes()
                if len(raw) != expected_size or hashlib.sha256(raw).hexdigest() != expected_sha:
                    raise StorageError("staged integrity mismatch")
                committed_path = self.committed_dir / rel
                self._write_blob_atomic(committed_path, raw)
                conn.execute(
                    "UPDATE artifacts SET state = 'committed' WHERE artifact_id = ? AND revision = ?",
                    (aid, rev),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return {
            "artifact_id": aid,
            "revision": rev,
            "tier": tier,
            "state": "committed",
            "sha256": expected_sha,
            "size_bytes": expected_size,
            "synthetic": True,
        }

    def abort_staging(self, artifact_id: str, revision: str) -> dict:
        """Abort a staged artifact without touching any committed revision."""
        aid = _check_id(artifact_id)
        rev = _check_revision(revision)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT state, blob_relpath FROM artifacts WHERE artifact_id = ? AND revision = ?",
                    (aid, rev),
                ).fetchone()
                if row is None or row[0] != "staged":
                    raise StorageError("artifact not staged")
                rel = row[1]
                conn.execute(
                    "UPDATE artifacts SET state = 'aborted' WHERE artifact_id = ? AND revision = ?",
                    (aid, rev),
                )
                other_refs = conn.execute(
                    "SELECT COUNT(*) FROM artifacts WHERE blob_relpath = ? AND state IN ('staged', 'committed')",
                    (rel,),
                ).fetchone()[0]
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        if other_refs == 0:
            stage_path = self.staging_dir / rel
            if stage_path.exists():
                stage_path.unlink()
        return {"artifact_id": aid, "revision": rev, "state": "aborted", "synthetic": True}

    def record_handoff_receipt(
        self,
        receipt_id: str,
        artifact_id: str,
        revision: str,
        artifact_sha256: str,
        consumer_id: str,
    ) -> dict:
        """Transactionally bind a consumer handoff receipt to a committed artifact."""
        rid = _check_id(receipt_id)
        aid = _check_id(artifact_id)
        rev = _check_revision(revision)
        digest = _check_sha256(artifact_sha256)
        cid = _check_id(consumer_id)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT state, sha256 FROM artifacts WHERE artifact_id = ? AND revision = ?",
                    (aid, rev),
                ).fetchone()
                if row is None or row[0] != "committed":
                    raise StorageError("committed artifact required")
                if row[1] != digest:
                    raise StorageError("handoff digest mismatch")
                existing = conn.execute(
                    "SELECT receipt_id FROM handoff_receipts WHERE receipt_id = ?",
                    (rid,),
                ).fetchone()
                if existing is not None:
                    raise StorageError("duplicate receipt")
                conn.execute(
                    """
                    INSERT INTO handoff_receipts
                    (receipt_id, artifact_id, revision, artifact_sha256, consumer_id)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (rid, aid, rev, digest, cid),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return {
            "receipt_id": rid,
            "artifact_id": aid,
            "revision": rev,
            "artifact_sha256": digest,
            "consumer_id": cid,
            "synthetic": True,
            "publication_eligible": False,
        }

    def read_committed(self, artifact_id: str, revision: str, *, principal_role: str) -> bytes:
        """Read committed artifact bytes after tier role check and SHA-256 verification."""
        aid = _check_id(artifact_id)
        rev = _check_revision(revision)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT tier, state, sha256, size_bytes, blob_relpath FROM artifacts WHERE artifact_id = ? AND revision = ?",
                (aid, rev),
            ).fetchone()
        if row is None or row[1] != "committed":
            raise StorageError("artifact unavailable")
        tier, _, expected_sha, expected_size, rel = row
        _check_role_for_tier(principal_role, tier)
        path = self.committed_dir / rel
        if not path.is_file():
            raise StorageError("committed bytes missing")
        raw = path.read_bytes()
        if len(raw) != expected_size or hashlib.sha256(raw).hexdigest() != expected_sha:
            raise StorageError("committed integrity mismatch")
        return raw

    def verify_metadata_snapshot(self, artifact_id: str, revision: str, *, principal_role: str) -> dict:
        """Verify stored metadata identity without opening raw bytes (content_verified=False)."""
        aid = _check_id(artifact_id)
        rev = _check_revision(revision)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT tier, state, sha256, size_bytes FROM artifacts WHERE artifact_id = ? AND revision = ?",
                (aid, rev),
            ).fetchone()
        if row is None:
            raise StorageError("artifact unavailable")
        tier, state, expected_sha, expected_size = row
        _check_role_for_tier(principal_role, tier)
        return {
            "artifact_id": aid,
            "revision": rev,
            "tier": tier,
            "state": state,
            "sha256": expected_sha,
            "size_bytes": expected_size,
            "content_verified": False,
            "synthetic": True,
        }

    def policy_summary(self) -> dict:
        """Return separate synthetic access, lifecycle and backup tier descriptors."""
        return {
            "synthetic": True,
            "production_eligible": False,
            "tiers": {
                TIER_RESTRICTED: {
                    "allowed_roles": ["reviewer"],
                    "public_export": False,
                    "backup_isolation": "restricted_only",
                },
                TIER_PUBLIC: {
                    "allowed_roles": ["delivery", "operator", "reviewer"],
                    "public_export": False,
                    "backup_isolation": "public_artifact_tier",
                },
            },
        }
