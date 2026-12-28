"""Synthetic hostile ZIP tests. Archives are built in memory; nothing is written to disk."""
import io
import stat
import struct
import tarfile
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


def make_tar(name, payload, fmt):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=fmt) as archive:
        entry = tarfile.TarInfo(name)
        entry.size = len(payload)
        archive.addfile(entry, io.BytesIO(payload))
    return buffer.getvalue()


def make_v7_tar(name, payload):
    raw = bytearray(make_tar(name, payload, tarfile.USTAR_FORMAT))
    raw[257:512] = b"\x00" * (512 - 257)
    chksum = 256 + sum(raw[:148]) + sum(raw[156:512])
    raw[148:156] = f"{chksum:06o}\x00 ".encode("ascii")
    return bytes(raw)


class _NonSeekableWriter:
    def __init__(self):
        self._buf = io.BytesIO()

    def write(self, data):
        return self._buf.write(data)

    def flush(self):
        return None

    def seekable(self):
        return False

    def tell(self):
        return self._buf.tell()

    def getvalue(self):
        return self._buf.getvalue()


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

    def test_spoofed_compress_size_bomb_is_refused(self):
        bomb = bytearray(make_zip([("bomb.json", b"0" * (1024 * 1024))]))
        self.assertLess(len(bomb), 2048)
        central = bomb.rfind(b"PK\x01\x02")
        # Spoof Central Directory compress_size larger than the archive bytes
        # so the declared ratio drops below the default 100:1 limit.
        struct.pack_into("<I", bomb, central + 20, 20_000)
        self.refuse(bytes(bomb), "compression_ratio")
        self.refuse(bytes(bomb), "compression_ratio", member="bomb.json")

        # Spoofing both local and central compress_size must still be refused.
        local = bomb.find(b"PK\x03\x04")
        struct.pack_into("<I", bomb, local + 18, 20_000)
        self.refuse(bytes(bomb), "compression_ratio")
        self.refuse(bytes(bomb), "compression_ratio", member="bomb.json")

        # Even when a large sibling member makes len(archive) > spoofed
        # compress_size, the bomb member's physical byte span still bounds it.
        pad = bytes((i * 73 + 19) & 0xFF for i in range(65_536))
        paired = bytearray(make_zip([
            (info("bomb.json", compress_type=zipfile.ZIP_DEFLATED), b"0" * (1024 * 1024)),
            (info("pad.bin", compress_type=zipfile.ZIP_STORED), pad),
        ]))
        self.assertGreater(len(paired), 65_536)
        first_cd = paired.find(b"PK\x01\x02")
        struct.pack_into("<I", paired, first_cd + 20, 20_000)
        self.refuse(bytes(paired), "compression_ratio")
        self.refuse(bytes(paired), "compression_ratio", member="bomb.json")

        # Even a large archive comment after EOCD cannot disguise a spoofed
        # compress_size because available payload bytes stop at start_dir.
        commented_buf = io.BytesIO()
        with zipfile.ZipFile(commented_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("bomb.json", b"0" * (1024 * 1024))
            zf.comment = b"c" * 40_000
        commented = bytearray(commented_buf.getvalue())
        self.assertGreater(len(commented), 40_000)
        cd = commented.rfind(b"PK\x01\x02")
        struct.pack_into("<I", commented, cd + 20, 20_000)
        self.refuse(bytes(commented), "compression_ratio")
        self.refuse(bytes(commented), "compression_ratio", member="bomb.json")

        # Deflated member declaring a larger uncompressed size than it emits
        # is refused while reading.
        inflated = bytearray(make_zip([("x.json", b'{"synthetic": true}')], zipfile.ZIP_DEFLATED))
        cd = inflated.rfind(b"PK\x01\x02")
        struct.pack_into("<I", inflated, cd + 24, 200)
        self.refuse(bytes(inflated), "member_size_mismatch", member="x.json")

    def test_overlapping_and_out_of_bounds_compress_size_are_refused(self):
        # Single non-bomb member with spoofed compress_size past Central Directory.
        single = bytearray(make_zip([("a.json", b'{"ok":true}')], zipfile.ZIP_STORED))
        cd = single.rfind(b"PK\x01\x02")
        struct.pack_into("<I", single, cd + 20, 50_000)
        self.refuse(bytes(single), "archive_malformed")

        # First member's spoofed compress_size overlaps the second member.
        two = bytearray(make_zip([
            ("a.json", b'{"a":1}'),
            ("b.json", b'{"b":2}'),
        ], zipfile.ZIP_STORED))
        first_cd = two.find(b"PK\x01\x02")
        struct.pack_into("<I", two, first_cd + 20, 200)
        self.refuse(bytes(two), "member_overlap")

        # Non-empty member cannot declare zero compressed bytes.
        zero_cs = bytearray(make_zip([("small.json", b'{"a":1}')], zipfile.ZIP_STORED))
        cd = zero_cs.rfind(b"PK\x01\x02")
        struct.pack_into("<I", zero_cs, cd + 20, 0)
        self.refuse(bytes(zero_cs), "archive_malformed")

    def test_renamed_nested_tar_archives_are_refused(self):
        payload = b'{"synthetic": "' + SENTINEL.encode() + b'"}'
        cases = (
            ("ustar", make_tar("inner.json", payload, tarfile.USTAR_FORMAT)),
            ("pax", make_tar("inner.json", payload, tarfile.PAX_FORMAT)),
            ("gnu", make_tar("inner.json", payload, tarfile.GNU_FORMAT)),
            ("v7", make_v7_tar("inner.json", payload)),
        )
        for label, tar_bytes in cases:
            for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                with self.subTest(format=label, compression=compression):
                    data = make_zip([("payload.bin", tar_bytes)], compression)
                    self.refuse(data, "nested_archive", member="payload.bin")

        # Explicit .tar suffix is refused before reading member content.
        ustar_bytes = make_tar("inner.json", payload, tarfile.USTAR_FORMAT)
        self.refuse(make_zip([("nested.tar", ustar_bytes)], zipfile.ZIP_STORED), "nested_archive")

        # Non-standard GNU version bytes with a valid TAR checksum are refused.
        alt_gnu = bytearray(make_tar("inner.json", payload, tarfile.GNU_FORMAT))
        alt_gnu[257:265] = b"ustar \x00\x00"
        chksum = 256 + sum(alt_gnu[:148]) + sum(alt_gnu[156:512])
        alt_gnu[148:156] = f"{chksum:06o}\x00 ".encode("ascii")
        self.refuse(make_zip([("alt.bin", bytes(alt_gnu))], zipfile.ZIP_STORED),
                    "nested_archive", member="alt.bin")

    def test_benign_archives_and_ustar_text_have_no_false_positives(self):
        # Plain JSON text containing "ustar " at byte offset 257 is not a TAR header.
        prefix = b'{"note":"'
        text_payload = prefix + b"a" * (257 - len(prefix)) + b"ustar " + b"b" * 300 + b'"}'
        self.assertEqual(text_payload[257:263], b"ustar ")
        text_zip = make_zip([("notes.json", text_payload)])
        self.assertEqual(read_zip_member(text_zip, "notes.json"), text_payload)

        # Empty archive and empty regular members (stored and deflated) stay valid.
        self.assertEqual(inspect_zip(make_zip([])), ())
        for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            empty_zip = make_zip([("empty.json", b"")], compression)
            self.assertEqual(read_zip_member(empty_zip, "empty.json"), b"")

        # ZIP64 extra fields in local and central headers stay valid.
        z64_buf = io.BytesIO()
        with zipfile.ZipFile(z64_buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            with archive.open("zip64.json", "w", force_zip64=True) as stream:
                stream.write(b'{"zip64": true}')
        self.assertEqual(read_zip_member(z64_buf.getvalue(), "zip64.json"), b'{"zip64": true}')

        # Streaming ZIP with data descriptors (flag bit 3) stays valid.
        writer = _NonSeekableWriter()
        with zipfile.ZipFile(writer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("first.json", b'{"n": 1}')
            archive.writestr("second.json", b'{"n": 2}')
        streamed = writer.getvalue()
        self.assertEqual(read_zip_member(streamed, "first.json"), b'{"n": 1}')
        self.assertEqual(read_zip_member(streamed, "second.json"), b'{"n": 2}')

        # Central directory entries listed in reverse physical order stay valid
        # and keep their central-directory order in inspect_zip().
        ordered_zip = make_zip([("a.json", b'{"a": 1}'), ("b.json", b'{"b": 2}')], zipfile.ZIP_STORED)
        first_cd = ordered_zip.find(b"PK\x01\x02")
        second_cd = ordered_zip.find(b"PK\x01\x02", first_cd + 4)
        eocd = ordered_zip.rfind(b"PK\x05\x06")
        reversed_cd_zip = (
            ordered_zip[:first_cd]
            + ordered_zip[second_cd:eocd]
            + ordered_zip[first_cd:second_cd]
            + ordered_zip[eocd:]
        )
        members = inspect_zip(reversed_cd_zip)
        self.assertEqual([m.name for m in members], ["b.json", "a.json"])
        self.assertEqual(read_zip_member(reversed_cd_zip, "a.json"), b'{"a": 1}')
        self.assertEqual(read_zip_member(reversed_cd_zip, "b.json"), b'{"b": 2}')


if __name__ == "__main__":
    unittest.main()
