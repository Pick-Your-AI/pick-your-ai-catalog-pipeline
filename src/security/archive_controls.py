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


def _inspect(archive, infos, limits):
    if len(infos) > limits.max_members:
        raise UnsafeArchiveError("too_many_members")
    seen = set()
    offsets = set()
    total = 0
    members = []
    for info in infos:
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
        is_dir = info.is_dir()
        if is_dir and info.file_size:
            raise UnsafeArchiveError("member_not_regular")
        if not is_dir and info.filename.lower().endswith(_NESTED_SUFFIXES):
            raise UnsafeArchiveError("nested_archive")
        if info.file_size > limits.max_member_bytes:
            raise UnsafeArchiveError("member_too_large")
        if info.file_size > limits.max_ratio * max(info.compress_size, 1):
            raise UnsafeArchiveError("compression_ratio")
        total += info.file_size
        if total > limits.max_total_bytes:
            raise UnsafeArchiveError("total_size_exceeded")
        members.append(ArchiveMember(info.filename, info.file_size, is_dir))
    return tuple(members)


def inspect_zip(data, limits: ArchiveLimits = ArchiveLimits()):
    """Check the archive directory and return its members. Reads no member data.

    Declared sizes come from the archive and can be false; ``read_zip_member``
    counts the real bytes again while it decompresses.
    """
    archive, infos = _open(data, limits)
    with archive:
        return _inspect(archive, infos, limits)


def read_zip_member(data, name, limits: ArchiveLimits = ArchiveLimits()) -> bytes:
    """Return one regular member's bytes after all archive checks pass.

    Decompression stops as soon as the output passes the declared size or the
    member limit. A CRC mismatch, a nested archive signature in the content, a
    directory or an unknown name is refused.
    """
    archive, infos = _open(data, limits)
    with archive:
        members = _inspect(archive, infos, limits)
        matches = [i for i, member in enumerate(members) if member.name == name]
        if type(name) is not str or len(matches) != 1:
            raise UnsafeArchiveError("member_not_found")
        info = infos[matches[0]]
        if info.is_dir():
            raise UnsafeArchiveError("member_not_regular")
        cap = min(info.file_size, limits.max_member_bytes)
        out = bytearray()
        failed = None
        try:
            with archive.open(info) as stream:
                while True:
                    chunk = stream.read(_CHUNK)
                    if not chunk:
                        break
                    out += chunk
                    if len(out) > cap:
                        failed = "member_size_mismatch"
                        break
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError,
                RuntimeError, ValueError, OSError):
            failed = "member_malformed"
        if failed:
            raise UnsafeArchiveError(failed)
        if len(out) != info.file_size:
            raise UnsafeArchiveError("member_size_mismatch")
        if bytes(out[:8]).startswith(_ARCHIVE_MAGIC):
            raise UnsafeArchiveError("nested_archive")
        return bytes(out)
