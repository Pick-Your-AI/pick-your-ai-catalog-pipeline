"""Synthetic, offline typed-value normalizers for CP-05.03.

Each call returns a record with the original input, the transformation version,
the interpretation that was applied, and the canonical output. A normalizer
rejects what it cannot read exactly. It never guesses a unit, a date order, a
time zone, a version scheme or a number format. Output is a proposal for
review. It does not grant source rights or make a value publication eligible.
Error messages are fixed text and never contain the submitted value.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Context, Decimal, Inexact, InvalidOperation

TRANSFORMATION_VERSION = "synthetic-normalization-0.1"
UNIT_TABLE_VERSION = "synthetic-units-0.1"

MAX_INPUT_LENGTH = 256
# Bound on the final canonical plain string: at most MAX_EXPONENT + 1 digits
# before the decimal point and at most MAX_EXPONENT digits after it. The same
# rule applies to zero. It is checked on the value that is formatted.
MAX_EXPONENT = 1000
STATES = ("present", "absent", "unknown", "empty", "not_applicable")
FAMILIES = ("decimal", "quantity", "date", "datetime", "version", "text")

# Exact integer factors to the base unit of each dimension. No float is used.
_UNITS = {
    "information": {
        "B": 1, "kB": 10**3, "MB": 10**6, "GB": 10**9, "TB": 10**12,
        "KiB": 2**10, "MiB": 2**20, "GiB": 2**30, "TiB": 2**40,
    },
    "power": {"W": 1, "kW": 10**3},
    "duration": {"ms": 1, "s": 10**3, "min": 60 * 10**3, "h": 3600 * 10**3},
}
_BASE = {"information": "B", "power": "W", "duration": "ms"}

_DECIMAL_RE = re.compile(r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_ISO_DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})\Z")
_SLASH_DATE_RE = re.compile(r"^([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})\Z")
_ISO_DATETIME_RE = re.compile(
    r"^([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]{1,9}))?"
    r"(Z|[+-][0-9]{2}:[0-9]{2})\Z")
_SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-((?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?\Z")


class NormalizationError(ValueError):
    """Fixed diagnostics only: never embed the submitted value."""


def _reject(reason: str):
    raise NormalizationError(reason)


def _decimal_exact(text: str) -> Decimal:
    if not isinstance(text, str) or not text or len(text) > MAX_INPUT_LENGTH:
        _reject("invalid decimal")
    if not _DECIMAL_RE.match(text):
        _reject("invalid decimal")
    try:
        value = Decimal(text, context=Context(prec=MAX_INPUT_LENGTH + 8, traps=[InvalidOperation]))
    except InvalidOperation:
        _reject("invalid decimal")
    if not value.is_finite():
        _reject("decimal out of range")
    return value


def _plain_size(value: Decimal) -> tuple:
    """Digits before and after the point of format(value, "f"), without formatting."""
    _, digits, exponent = value.as_tuple()
    whole = len(digits) + exponent if value != 0 else 1
    return max(1, whole), max(0, -exponent)


def _plain(value: Decimal) -> str:
    """Exact plain-notation string. Trailing zeros (precision) are kept.

    Rejects a value outside the bound before the string is built.
    """
    whole, frac = _plain_size(value)
    if whole > MAX_EXPONENT + 1 or frac > MAX_EXPONENT:
        _reject("decimal out of range")
    text = format(value, "f")
    return text[1:] if value == 0 and text.startswith("-") else text


def normalize_decimal(text: str) -> dict:
    """Exact decimal. Scientific notation is expanded without rounding.

    Comma separators are rejected because their meaning depends on locale.
    """
    value = _decimal_exact(text)
    sign, digits, exponent = value.as_tuple()
    return {"canonical": _plain(value), "sign": "-" if sign and value != 0 else "+",
            "digits": "".join(map(str, digits)), "exponent": exponent}


def normalize_quantity(text: str, unit: str, dimension: str, target_unit: str | None = None) -> dict:
    """Decimal quantity with an explicit unit and dimension.

    A unit outside the stated dimension is rejected. A conversion that cannot
    be written as an exact decimal is rejected. A unit is never inferred.
    """
    if not isinstance(dimension, str) or dimension not in _UNITS:
        _reject("unknown dimension")
    table = _UNITS[dimension]
    target = _BASE[dimension] if target_unit is None else target_unit
    if not isinstance(unit, str) or not isinstance(target, str) or unit not in table or target not in table:
        _reject("unit not in dimension")
    value = _decimal_exact(text)
    # Early stop for a non-zero value that no unit factor (at most 2**40) can
    # bring back inside the bound. It only rejects what the final check would
    # also reject, and keeps the arithmetic inside the context limits.
    if value != 0 and abs(value.adjusted()) > 2 * MAX_EXPONENT:
        _reject("decimal out of range")
    ctx = Context(prec=MAX_INPUT_LENGTH * 2, traps=[InvalidOperation, Inexact])
    try:
        base = ctx.multiply(value, Decimal(table[unit]))
        converted = ctx.divide(base, Decimal(table[target]))
    except (InvalidOperation, Inexact):
        _reject("conversion not exact")
    shown = value if unit == target else (converted.normalize(ctx) if converted != 0 else Decimal(0))
    return {"canonical": _plain(shown),
            "unit": target, "dimension": dimension, "source_unit": unit,
            "unit_table_version": UNIT_TABLE_VERSION}


def normalize_date(text: str, order: str | None = None) -> dict:
    """ISO 8601 calendar date. A slash date needs an explicit order (dmy or mdy)."""
    if not isinstance(text, str) or len(text) > MAX_INPUT_LENGTH:
        _reject("invalid date")
    m = _ISO_DATE_RE.match(text)
    if m:
        y, mo, d = (int(g) for g in m.groups())
        interpretation = "iso8601"
    else:
        m = _SLASH_DATE_RE.match(text)
        if not m or order not in ("dmy", "mdy"):
            _reject("invalid or ambiguous date")
        a, b, y = (int(g) for g in m.groups())
        d, mo = (a, b) if order == "dmy" else (b, a)
        interpretation = order
    try:
        value = date(y, mo, d)
    except ValueError:
        _reject("invalid date")
    return {"canonical": value.isoformat(), "interpretation": interpretation}


def normalize_datetime(text: str) -> dict:
    """ISO 8601 date-time with an explicit offset. A missing offset is rejected."""
    if not isinstance(text, str) or len(text) > MAX_INPUT_LENGTH:
        _reject("invalid datetime")
    m = _ISO_DATETIME_RE.match(text)
    if not m:
        _reject("invalid datetime or missing offset")
    day, hh, mm, ss, frac, zone = m.groups()
    try:
        base = date.fromisoformat(day)
        if int(hh) > 23 or int(mm) > 59 or int(ss) > 59:
            raise ValueError
        if zone == "Z":
            offset = timedelta(0)
        else:
            oh, om = int(zone[1:3]), int(zone[4:6])
            if oh > 23 or om > 59:
                raise ValueError
            offset = (1 if zone[0] == "+" else -1) * timedelta(hours=oh, minutes=om)
        local = datetime(base.year, base.month, base.day, int(hh), int(mm), int(ss),
                         tzinfo=timezone(offset))
        utc = local.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        _reject("invalid datetime or missing offset")
    fraction = (frac or "").rstrip("0")
    whole = utc.isoformat(timespec="seconds").removesuffix("+00:00")
    canonical = whole + ("." + fraction if fraction else "") + "Z"
    return {"canonical": canonical, "interpretation": "iso8601-offset", "source_offset": zone}


def normalize_version(text: str) -> dict:
    """Strict semantic version. Other schemes are rejected, not coerced."""
    if not isinstance(text, str) or len(text) > MAX_INPUT_LENGTH:
        _reject("invalid version")
    m = _SEMVER_RE.match(text)
    if not m:
        _reject("invalid version")
    major, minor, patch, pre, build = m.groups()
    return {"canonical": text, "scheme": "semver-2.0.0", "major": int(major), "minor": int(minor),
            "patch": int(patch), "prerelease": pre, "build": build}


def normalize_text(text: str) -> dict:
    """Syntactic cleanup only: NFC form, no control characters, trimmed ends.

    Case, spelling and meaning are not changed. Display names stay readable.
    """
    if not isinstance(text, str) or len(text) > MAX_INPUT_LENGTH:
        _reject("invalid text")
    if any(unicodedata.category(c) in ("Cc", "Cs", "Co", "Cn") for c in text):
        _reject("invalid text")
    out = unicodedata.normalize("NFC", text).strip()
    if not out:
        _reject("invalid text")
    return {"canonical": out, "unicode_form": "NFC"}


_DISPATCH = {
    "decimal": lambda v, o: normalize_decimal(v),
    "quantity": lambda v, o: normalize_quantity(v, o.get("unit"), o.get("dimension"), o.get("target_unit")),
    "date": lambda v, o: normalize_date(v, o.get("order")),
    "datetime": lambda v, o: normalize_datetime(v),
    "version": lambda v, o: normalize_version(v),
    "text": lambda v, o: normalize_text(v),
}


def normalize_field(family: str, state: str, value: str | None = None, options: dict | None = None,
                    retain_original: bool = True) -> dict:
    """Normalize one field and return an auditable record.

    state is one of present, absent, unknown, empty, not_applicable. Only
    present carries a value. Empty means the source gave an empty string. Absent
    means the source had no field. Unknown and not_applicable are never turned
    into zero, false or an empty string.

    retain_original=False keeps only a SHA-256 of the original, for a source
    whose terms do not permit storing the value.
    """
    if family not in _DISPATCH:
        _reject("unknown field family")
    if state not in STATES:
        _reject("unknown state")
    if (state == "present") != (value is not None) or (state == "present" and value == ""):
        _reject("state and value disagree")
    record = {"synthetic": True, "publication_eligible": False,
              "transformation_version": TRANSFORMATION_VERSION, "family": family, "state": state,
              "input": None, "input_sha256": None, "output": None, "interpretation": None}
    if state == "present":
        out = _DISPATCH[family](value, options or {})
        record["output"] = out["canonical"]
        record["interpretation"] = {k: v for k, v in out.items() if k != "canonical"}
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
        record["input_sha256"] = digest
        if retain_original:
            record["input"] = value
    return record
