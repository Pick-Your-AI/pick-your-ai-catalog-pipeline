"""Bounded, offline ZIP inspection for untrusted source archives (CP-13.02 draft).

This module reads a ZIP archive from bytes in memory. It never writes to a
file system, never extracts to a path and never follows a link. It returns
member bytes to the caller only after the archive as a whole and the member
pass the checks below. It is NOT a rights gate, a malware scanner or a
production admission decision, and it does not handle TAR, 7z or other formats:
those are refused until a separate reviewed control exists.

Errors carry a fixed ``code`` and fixed text. They never echo member names or
content, because both come from untrusted sources.
"""
from __future__ import annotations

from dataclasses import dataclass
import io
import stat
import struct
import unicodedata
import zipfile
import zlib

_ARCHIVE_MAGIC = (
    b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08",  # ZIP
    b"\x1f\x8b",                                  # gzip
    b"BZh",                                       # bzip2
    b"\xfd7zXZ\x00",                              # xz
    b"7z\xbc\xaf\x27\x1c",                        # 7z
    b"Rar!\x1a\x07",                              # RAR
)
_TAR_HEADER_BYTES = 512
_TAR_MAGIC_OFFSET = 257
_TAR_MAGIC = (
    b"ustar\x00",     # POSIX ustar / PAX
    b"ustar ",        # GNU tar
)
_V7_TAR_TYPES = frozenset((0, ord("0"), ord("1"), ord("2"), ord("3"), ord("4"), ord("5"), ord("6"), ord("7")))
_LOCAL_HEADER_FIXED_BYTES = 30
_NESTED_SUFFIXES = (".zip", ".jar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".tar")
_ALLOWED_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
_CHUNK = 65_536


class UnsafeArchiveError(ValueError):
    """An archive or member is refused. ``code`` is fixed; no input is echoed."""

    def __init__(self, code: str):
        super().__init__("Archive refused: " + code)
        self.code = code


@dataclass(frozen=True)
class ArchiveLimits:
    max_archive_bytes: int = 16 * 1024 * 1024
    max_members: int = 1_000
    max_member_bytes: int = 8 * 1024 * 1024
    max_total_bytes: int = 64 * 1024 * 1024
    max_ratio: int = 100
    max_name_length: int = 255
    max_name_depth: int = 16

    def __post_init__(self):
        for name in self.__dataclass_fields__:
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError("All archive limits must be positive integers")


@dataclass(frozen=True)
class ArchiveMember:
    name: str
    size: int
    is_dir: bool


def _check_name(name, limits):
    if type(name) is not str or not 0 < len(name) <= limits.max_name_length:
        return "member_name_invalid"
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in name) or "\\" in name:
        return "member_name_invalid"
    if name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        return "member_path_absolute"
    body = name[:-1] if name.endswith("/") else name
    segments = body.split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        return "member_path_traversal"
    if len(segments) > limits.max_name_depth:
        return "member_path_too_deep"
    return None


def _check_type(info):
    mode = info.external_attr >> 16
    if mode == 0:
        return None
    kind = stat.S_IFMT(mode)
    if kind == stat.S_IFLNK:
        return "member_is_symlink"
    if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
        return "member_not_regular"
    if mode & (stat.S_ISUID | stat.S_ISGID):
        return "member_not_regular"
    return None


def _open(data, limits):
    if type(data) is not bytes:
        raise UnsafeArchiveError("archive_not_bytes")
    if len(data) > limits.max_archive_bytes:
        raise UnsafeArchiveError("archive_too_large")
    # Refuse leading bytes before the first record (polyglot files).
    if not (data.startswith(b"PK\x03\x04") or data.startswith(b"PK\x05\x06")):
        raise UnsafeArchiveError("archive_not_zip")
    archive = None
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        infos = archive.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError,
            ValueError, OSError, EOFError, KeyError, UnicodeDecodeError):
        infos = None
    # Raise outside the handler so no exception keeps a member name as context.
    if infos is None:
        raise UnsafeArchiveError("archive_malformed")
    return archive, infos


def _parse_tar_octal(field: bytes) -> int | None:
    nul = field.find(0)
    if nul >= 0:
        field = field[:nul]
    stripped = field.strip(b" ")
    if not stripped or not all(0x30 <= b <= 0x37 for b in stripped):
        return None
    return int(stripped, 8)


def _tar_checksum_matches(header: bytes | bytearray) -> bool:
    chksum = _parse_tar_octal(bytes(header[148:156]))
    if chksum is None:
        return False
    unsigned_sum = 256 + sum(header[:148]) + sum(header[156:_TAR_HEADER_BYTES])
    if chksum == unsigned_sum:
        return True
    signed_sum = 256 + sum(struct.unpack_from("148b8x356b", header))
    return chksum == signed_sum


def _has_nested_archive_signature(content: bytes | bytearray) -> bool:
    if bytes(content[:8]).startswith(_ARCHIVE_MAGIC):
        return True
    if len(content) >= _TAR_MAGIC_OFFSET + 6:
        if bytes(content[_TAR_MAGIC_OFFSET:_TAR_MAGIC_OFFSET + 6]) == b"ustar\x00":
            return True
    if len(content) >= _TAR_MAGIC_OFFSET + 8:
        if bytes(content[_TAR_MAGIC_OFFSET:_TAR_MAGIC_OFFSET + 8]) == b"ustar  \x00":
            return True
    if len(content) >= _TAR_HEADER_BYTES and _tar_checksum_matches(content[:_TAR_HEADER_BYTES]):
        if bytes(content[_TAR_MAGIC_OFFSET:_TAR_MAGIC_OFFSET + 6]) in _TAR_MAGIC:
            return True
        if (
            content[0] != 0
            and content[156] in _V7_TAR_TYPES
            and bytes(content[_TAR_MAGIC_OFFSET:_TAR_HEADER_BYTES]) == b"\x00" * (_TAR_HEADER_BYTES - _TAR_MAGIC_OFFSET)
            and _parse_tar_octal(bytes(content[100:108])) is not None
            and _parse_tar_octal(bytes(content[124:136])) is not None
            and _parse_tar_octal(bytes(content[136:148])) is not None
        ):
            return True
    return False


def _local_payload_start(data: bytes, header_offset: int, start_dir: int) -> int:
    if type(header_offset) is not int or header_offset < 0:
        raise UnsafeArchiveError("archive_malformed")
    if header_offset + _LOCAL_HEADER_FIXED_BYTES > start_dir:
        raise UnsafeArchiveError("archive_malformed")
    if data[header_offset:header_offset + 4] != b"PK\x03\x04":
        raise UnsafeArchiveError("archive_malformed")
    fname_len, extra_len = struct.unpack_from("<HH", data, header_offset + 26)
    payload_start = header_offset + _LOCAL_HEADER_FIXED_BYTES + fname_len + extra_len
    if payload_start > start_dir:
        raise UnsafeArchiveError("archive_malformed")
    return payload_start


def _inspect(archive, infos, data, limits):
    if len(infos) > limits.max_members:
        raise UnsafeArchiveError("too_many_members")
    archive_size = len(data)
    start_dir = getattr(archive, "start_dir", archive_size)
    if type(start_dir) is not int or not 0 <= start_dir <= archive_size:
        raise UnsafeArchiveError("archive_malformed")
    seen = set()
    offsets = set()
    located = []
    for index, info in enumerate(infos):
        # orig_filename keeps a NUL that zipfile cuts from ``filename``.
        code = (_check_name(info.orig_filename, limits) or _check_name(info.filename, limits)
                or _check_type(info))
        if code:
            raise UnsafeArchiveError(code)
        folded = unicodedata.normalize("NFC", info.filename).casefold().rstrip("/")
        if folded in seen:
            raise UnsafeArchiveError("member_name_duplicate")
        seen.add(folded)
        if info.header_offset in offsets:
            raise UnsafeArchiveError("member_overlap")
        offsets.add(info.header_offset)
        if info.flag_bits & 0x1:
            raise UnsafeArchiveError("member_encrypted")
        if info.compress_type not in _ALLOWED_METHODS:
            raise UnsafeArchiveError("member_compression_unsupported")
        if info.file_size < 0 or info.compress_size < 0:
            raise UnsafeArchiveError("archive_malformed")
        is_dir = info.is_dir()
        if is_dir and info.file_size:
            raise UnsafeArchiveError("member_not_regular")
        if not is_dir and info.filename.lower().endswith(_NESTED_SUFFIXES):
            raise UnsafeArchiveError("nested_archive")
        payload_start = _local_payload_start(data, info.header_offset, start_dir)
        located.append((info.header_offset, payload_start, index))

    ordered = sorted(located, key=lambda item: item[0])
    bounds = {}
    for pos, (_header_offset, payload_start, index) in enumerate(ordered):
        has_next = pos + 1 < len(ordered)
        end_offset = ordered[pos + 1][0] if has_next else start_dir
        if payload_start > end_offset:
            raise UnsafeArchiveError("member_overlap")
        bounds[index] = (end_offset - payload_start, has_next)

    total = 0
    members = []
    effective_sizes = []
    for index, info in enumerate(infos):
        available_bytes, has_next = bounds[index]
        is_dir = info.is_dir()
        if info.file_size > limits.max_member_bytes:
            raise UnsafeArchiveError("member_too_large")
        effective_compress = min(info.compress_size, available_bytes, archive_size)
        if info.file_size > limits.max_ratio * max(effective_compress, 1):
            raise UnsafeArchiveError("compression_ratio")
        if info.compress_size > available_bytes:
            raise UnsafeArchiveError("member_overlap" if has_next else "archive_malformed")
        if info.file_size > 0 and info.compress_size == 0:
            raise UnsafeArchiveError("archive_malformed")
        total += info.file_size
        if total > limits.max_total_bytes:
            raise UnsafeArchiveError("total_size_exceeded")
        members.append(ArchiveMember(info.filename, info.file_size, is_dir))
        effective_sizes.append(effective_compress)
    if total > limits.max_ratio * max(archive_size, 1):
        raise UnsafeArchiveError("compression_ratio")
    return tuple(members), tuple(effective_sizes)


def inspect_zip(data, limits: ArchiveLimits = ArchiveLimits()):
    """Check the archive directory and return its members. Reads no member data.

    Declared sizes come from the archive and can be false; ``inspect_zip``
    bounds each member's compressed size by the bytes physically available in
    the archive, and ``read_zip_member`` counts the real bytes again while it
    decompresses.
    """
    archive, infos = _open(data, limits)
    with archive:
        members, _ = _inspect(archive, infos, data, limits)
        return members


def read_zip_member(data, name, limits: ArchiveLimits = ArchiveLimits()) -> bytes:
    """Return one regular member's bytes after all archive checks pass.

    Decompression stops as soon as the output passes the declared size, the
    member limit or the compression-ratio budget. A CRC mismatch, a nested
    archive signature in the content, a directory or an unknown name is
    refused.
    """
    archive, infos = _open(data, limits)
    with archive:
        members, effective_sizes = _inspect(archive, infos, data, limits)
        matches = [i for i, member in enumerate(members) if member.name == name]
        if type(name) is not str or len(matches) != 1:
            raise UnsafeArchiveError("member_not_found")
        idx = matches[0]
        info = infos[idx]
        if info.is_dir():
            raise UnsafeArchiveError("member_not_regular")
        ratio_cap = limits.max_ratio * max(effective_sizes[idx], 1)
        cap = min(info.file_size, limits.max_member_bytes, ratio_cap)
        out = bytearray()
        failed = None
        try:
            with archive.open(info) as stream:
                while True:
                    chunk = stream.read(min(_CHUNK, cap - len(out) + 1))
                    if not chunk:
                        break
                    out += chunk
                    if len(out) > cap:
                        failed = "compression_ratio" if len(out) > ratio_cap else "member_size_mismatch"
                        break
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError,
                RuntimeError, ValueError, OSError):
            failed = "member_malformed"
        if failed:
            raise UnsafeArchiveError(failed)
        if len(out) != info.file_size:
            raise UnsafeArchiveError("member_size_mismatch")
        if len(out) > ratio_cap:
            raise UnsafeArchiveError("compression_ratio")
        if _has_nested_archive_signature(out):
            raise UnsafeArchiveError("nested_archive")
        return bytes(out)
