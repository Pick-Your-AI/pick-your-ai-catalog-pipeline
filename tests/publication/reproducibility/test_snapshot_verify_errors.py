"""Bounded gzip verification and error-privacy tests for snapshot builds."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import tracemalloc
import unittest
import zlib

from src.publication.build import (
    MAX_SOURCE_BYTES,
    SnapshotError,
    _decompress_bounded,
    build_snapshot,
    canonical_bytes,
    deterministic_gzip,
    verify_snapshot,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "synthetic-source-set.json"
SENTINEL = "PRIVATE_SENTINEL_9481"


def _rebind_outputs(outputs: dict[str, bytes], **replacements: bytes) -> tuple[dict[str, bytes], str]:
    """Replace selected outputs and recompute manifest output digests."""
    updated = dict(outputs)
    updated.update(replacements)
    manifest = deepcopy(json.loads(outputs["manifest.json"].decode("utf-8")))
    for entry in manifest["outputs"]:
        body = updated[entry["name"]]
        entry["bytes"] = len(body)
        entry["sha256"] = hashlib.sha256(body).hexdigest()
    updated["manifest.json"] = canonical_bytes(manifest)
    trusted = hashlib.sha256(updated["manifest.json"]).hexdigest()
    return updated, trusted


def _make_zero_gzip_bomb(uncompressed_bytes: int) -> bytes:
    """Create a valid gzip stream expanding to uncompressed_bytes NUL bytes."""
    compressor = zlib.compressobj(9, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
    chunk = b"\x00" * (1024 * 1024)
    full_chunks, remainder = divmod(uncompressed_bytes, len(chunk))
    parts = [compressor.compress(chunk) for _ in range(full_chunks)]
    if remainder:
        parts.append(compressor.compress(b"\x00" * remainder))
    parts.append(compressor.flush())
    return b"".join(parts)


class SnapshotVerifyGzipErrorTests(unittest.TestCase):
    def setUp(self):
        self.outputs = build_snapshot(FIXTURE.read_bytes())
        self.manifest = json.loads(self.outputs["manifest.json"].decode("utf-8"))

    def assert_sanitized_gzip_rejection(self, gz_bytes: bytes) -> None:
        tampered, trusted = _rebind_outputs(self.outputs, **{"catalog.json.gz": gz_bytes})
        with self.assertRaises(SnapshotError) as ctx:
            verify_snapshot(tampered, expected_manifest_sha256=trusted)
        exc = ctx.exception
        self.assertEqual(str(exc), "Compressed projection differs from the catalog")
        self.assertIsNone(exc.__cause__)
        self.assertIsNone(exc.__context__)
        self.assertNotIn(SENTINEL, str(exc))

    def test_valid_snapshot_and_alternate_gzip_round_trip(self):
        trusted = hashlib.sha256(self.outputs["manifest.json"]).hexdigest()
        self.assertEqual(
            verify_snapshot(self.outputs, expected_manifest_sha256=trusted),
            self.manifest,
        )
        alt_gz = gzip.compress(self.outputs["catalog.json"], compresslevel=1, mtime=12345)
        rebound, alt_trusted = _rebind_outputs(self.outputs, **{"catalog.json.gz": alt_gz})
        self.assertEqual(
            verify_snapshot(rebound, expected_manifest_sha256=alt_trusted),
            json.loads(rebound["manifest.json"].decode("utf-8")),
        )

    def test_corrupt_deflate_raises_sanitized_snapshot_error(self):
        # Valid 10-byte gzip header followed by invalid deflate block bits (zlib.error -3).
        bad_deflate = (
            b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff"
            b"\xff\xff\xff\xff\x00\x00\x00\x00"
        )
        self.assert_sanitized_gzip_rejection(bad_deflate)

    def test_corrupt_headers_truncation_trailers_and_mismatches(self):
        valid = self.outputs["catalog.json.gz"]
        catalog = self.outputs["catalog.json"]
        cases = {
            "non_gzip_with_sentinel": (SENTINEL + " not a gzip payload").encode("utf-8"),
            "single_nul_byte": b"\x00",
            "unknown_compression_method": b"\x1f\x8b\x09\x00\x00\x00\x00\x00\x02\xff",
            "truncated_header": valid[:5],
            "truncated_deflate_body": valid[:-12],
            "truncated_trailer_1_byte": valid[:-1],
            "truncated_trailer_4_bytes": valid[:-4],
            "truncated_trailer_8_bytes": valid[:-8],
            "corrupt_crc32": valid[:-8] + bytes([valid[-8] ^ 1]) + valid[-7:],
            "corrupt_isize": valid[:-4] + bytes([valid[-4] ^ 1]) + valid[-3:],
            "trailing_garbage": valid + b"TRAILING_" + SENTINEL.encode("utf-8"),
            "shorter_valid_gzip": deterministic_gzip(b"{}\n"),
            "longer_by_one_byte": deterministic_gzip(catalog + b"\n"),
        }
        for name, gz_bytes in cases.items():
            with self.subTest(case=name):
                self.assert_sanitized_gzip_rejection(gz_bytes)

    def test_oversized_gzip_bomb_rejected_with_bounded_memory(self):
        bomb_uncompressed_bytes = 32 * 1024 * 1024
        bomb = _make_zero_gzip_bomb(bomb_uncompressed_bytes)
        self.assertLess(len(bomb), 128 * 1024)
        tampered, trusted = _rebind_outputs(self.outputs, **{"catalog.json.gz": bomb})

        was_tracing = tracemalloc.is_tracing()
        if not was_tracing:
            tracemalloc.start()
        try:
            tracemalloc.reset_peak()
            with self.assertRaises(SnapshotError) as ctx:
                verify_snapshot(tampered, expected_manifest_sha256=trusted)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            if not was_tracing:
                tracemalloc.stop()

        exc = ctx.exception
        self.assertEqual(str(exc), "Compressed projection differs from the catalog")
        self.assertIsNone(exc.__cause__)
        self.assertIsNone(exc.__context__)
        self.assertLess(
            peak,
            2 * 1024 * 1024,
            f"decompression allocated {peak} bytes for a {bomb_uncompressed_bytes}-byte bomb",
        )

    def test_oversized_catalog_rejected_without_decompressing(self):
        oversized_catalog = b" " * (MAX_SOURCE_BYTES + 1)
        matching_gz = deterministic_gzip(oversized_catalog)
        tampered, trusted = _rebind_outputs(
            self.outputs,
            **{"catalog.json": oversized_catalog, "catalog.json.gz": matching_gz},
        )

        was_tracing = tracemalloc.is_tracing()
        if not was_tracing:
            tracemalloc.start()
        try:
            tracemalloc.reset_peak()
            with self.assertRaises(SnapshotError) as ctx:
                verify_snapshot(tampered, expected_manifest_sha256=trusted)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            if not was_tracing:
                tracemalloc.stop()

        exc = ctx.exception
        self.assertEqual(str(exc), "Catalog is not a canonical synthetic catalog")
        self.assertIsNone(exc.__cause__)
        self.assertIsNone(exc.__context__)
        self.assertLess(
            peak,
            1 * 1024 * 1024,
            f"oversized catalog allocated {peak} bytes during verification",
        )

    def test_decompress_bounded_edges(self):
        payload = b"hello world"
        packed = deterministic_gzip(payload)
        self.assertEqual(_decompress_bounded(packed, len(payload)), payload)
        self.assertIsNone(_decompress_bounded(packed, len(payload) - 1))
        self.assertIsNone(_decompress_bounded(packed, -1))
        self.assertIsNone(_decompress_bounded(b"", 0))
        self.assertEqual(_decompress_bounded(deterministic_gzip(b""), 0), b"")


if __name__ == "__main__":
    unittest.main()
