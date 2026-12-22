"""Synthetic hostile ZIP tests. Archives are built in memory; nothing is written to disk."""
import io
import stat
import struct
import unittest
import warnings
import zipfile

from src.security.archive_controls import (
    ArchiveLimits, UnsafeArchiveError, inspect_zip, read_zip_member,
)

SENTINEL = "PRIVATE_SENTINEL_8810"


def make_zip(entries, compression=zipfile.ZIP_DEFLATED):
    """entries: list of (name or ZipInfo, bytes)."""
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # duplicate names are wanted here
        with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
            for name, data in entries:
                archive.writestr(name, data)
    return buffer.getvalue()


def patch_flags(data, bits):
    """Set general-purpose flag bits in every local and central header.

    zipfile clears flag_bits when it writes, so hostile flags need a byte patch.
    """
    data = bytearray(data)
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        start = data.find(signature)
        while start >= 0:
            flags = struct.unpack_from("<H", data, start + offset)[0]
            struct.pack_into("<H", data, start + offset, flags | bits)
            start = data.find(signature, start + 4)
    return bytes(data)


def info(name, mode=None, compress_type=zipfile.ZIP_DEFLATED):
    entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    entry.compress_type = compress_type
    if mode is not None:
        entry.external_attr = mode << 16
    return entry


class ArchiveTests(unittest.TestCase):
    def refuse(self, data, code=None, limits=ArchiveLimits(), member=None):
        with self.assertRaises(UnsafeArchiveError) as ctx:
            if member is None:
                inspect_zip(data, limits)
            else:
                read_zip_member(data, member, limits)
        if code:
            self.assertEqual(ctx.exception.code, code)
        self.assertIsNone(ctx.exception.__cause__)
        self.assertIsNone(ctx.exception.__context__)
        self.assertNotIn(SENTINEL, str(ctx.exception))
        return ctx.exception

    def test_clean_archive_is_read(self):
        data = make_zip([("synthetic/", b""), ("synthetic/models.json", b'{"synthetic": true}')])
        members = inspect_zip(data)
        self.assertEqual([m.name for m in members], ["synthetic/", "synthetic/models.json"])
        self.assertEqual(read_zip_member(data, "synthetic/models.json"), b'{"synthetic": true}')

    def test_path_traversal_and_absolute_names_are_refused(self):
        cases = {
            "../evil.json": "member_path_traversal",
            "a/../../evil.json": "member_path_traversal",
            "a/./b.json": "member_path_traversal",
            "a//b.json": "member_path_traversal",
            "/etc/" + SENTINEL: "member_path_absolute",
            "C:/Windows/x.json": "member_path_absolute",
            "/".join(["d"] * 17) + ".json": "member_path_too_deep",
        }
        for name, code in cases.items():
            with self.subTest(name=name):
                # writestr keeps names as given; zipfile only rewrites on extract.
                self.refuse(make_zip([(info(name), b"x")]), code)
        # zipfile cuts a name at NUL, both when it writes and in ``filename``
        # when it reads; patch the bytes and check the original name is refused.
        data = make_zip([("aQ.json", b"x")]).replace(b"aQ.json", b"a\x00.json")
        self.refuse(data, "member_name_invalid")
        # On Windows ZipInfo.__init__ rewrites os.sep ('\\') to '/'; patch raw bytes
        # so the archive actually contains a literal backslash member name.
        backslash_data = make_zip([(info("aX..Yb.json"), b"x")]).replace(b"aX..Yb.json", b"a\\..\\b.json")
        self.refuse(backslash_data, "member_name_invalid")

    def test_links_devices_and_setuid_are_refused(self):
        self.refuse(make_zip([(info("link", stat.S_IFLNK | 0o777), b"/etc/passwd")]),
                    "member_is_symlink")
        for mode in (stat.S_IFCHR | 0o644, stat.S_IFIFO | 0o644, stat.S_IFREG | stat.S_ISUID | 0o755):
            with self.subTest(mode=oct(mode)):
                self.refuse(make_zip([(info("x.json", mode), b"x")]), "member_not_regular")

    def test_duplicate_names_including_case_and_unicode_forms_are_refused(self):
        for names in (("a.json", "a.json"), ("A.json", "a.json"), ("\u00e9.json", "e\u0301.json"),
                      ("dir/", "dir")):
            with self.subTest(names=names):
                self.refuse(make_zip([(info(n), b"" if n.endswith("/") else b"x") for n in names]),
                            "member_name_duplicate")

    def test_compression_bomb_is_refused_before_decompression(self):
        bomb = make_zip([("zeros.json", b"0" * (4 * 1024 * 1024))])
        self.assertLess(len(bomb), 64 * 1024)
        self.refuse(bomb, "compression_ratio")
        self.refuse(bomb, "compression_ratio", member="zeros.json")

    def test_size_and_count_limits(self):
        data = make_zip([(f"f{i}.json", b"0123456789") for i in range(5)], zipfile.ZIP_STORED)
        self.refuse(data, "too_many_members", ArchiveLimits(max_members=4))
        self.refuse(data, "total_size_exceeded", ArchiveLimits(max_total_bytes=49))
        self.refuse(data, "member_too_large", ArchiveLimits(max_member_bytes=9))
        self.refuse(data, "archive_too_large", ArchiveLimits(max_archive_bytes=len(data) - 1))
        with self.assertRaises(ValueError):
            ArchiveLimits(max_members=0)

    def test_nested_archives_are_refused(self):
        inner = make_zip([("x.json", b"{}")])
        self.refuse(make_zip([("inner.zip", inner)], zipfile.ZIP_STORED), "nested_archive")
        self.refuse(make_zip([("inner.bin", inner)], zipfile.ZIP_STORED), "nested_archive",
                    member="inner.bin")
        self.refuse(make_zip([("data.json", b"\x1f\x8b\x08\x00rest")], zipfile.ZIP_STORED),
                    "nested_archive", member="data.json")

    def test_encryption_and_unusual_compression_are_refused(self):
        self.refuse(patch_flags(make_zip([("x.json", b"x")]), 0x1), "member_encrypted")
        self.refuse(make_zip([(info("x.json", compress_type=zipfile.ZIP_BZIP2), b"x" * 100)]),
                    "member_compression_unsupported")
        self.refuse(make_zip([(info("x.json", compress_type=zipfile.ZIP_LZMA), b"x" * 100)]),
                    "member_compression_unsupported")

    def test_polyglot_truncated_and_non_zip_input_is_refused(self):
        data = make_zip([("x.json", b"{}")])
        self.refuse(b"<html>" + data, "archive_not_zip")
        self.refuse(b"\x1f\x8b\x08\x00", "archive_not_zip")
        self.refuse(data[: len(data) // 2], "archive_malformed")
        self.refuse(bytearray(data), "archive_not_bytes")

    def test_false_declared_size_is_refused_while_reading(self):
        payload = b'{"synthetic": "' + SENTINEL.encode() + b'"}'
        data = bytearray(make_zip([("x.json", payload)], zipfile.ZIP_STORED))
        # Lower the declared size in the central directory record only.
        central = data.rfind(b"PK\x01\x02")
        struct.pack_into("<I", data, central + 24, len(payload) - 5)
        self.refuse(bytes(data), member="x.json")

    def test_crc_mismatch_is_refused(self):
        payload = b'{"synthetic": "' + SENTINEL.encode() + b'"}'
        data = bytearray(make_zip([("x.json", payload)], zipfile.ZIP_STORED))
        start = data.find(payload)
        data[start] ^= 0x01
        self.refuse(bytes(data), "member_malformed", member="x.json")

    def test_unknown_member_and_directory_reads_are_refused(self):
        data = make_zip([("d/", b""), ("d/x.json", b"{}")])
        self.refuse(data, "member_not_found", member="d/y.json")
        self.refuse(data, "member_not_found", member=123)
        self.refuse(data, "member_not_regular", member="d/")


if __name__ == "__main__":
    unittest.main()
