"""Offline rules shared by the example validator and the consumer packet checker.

The pinned jsonschema install has no date-time or uri format implementation, so
both callers check timestamps and source URLs here instead of relying on
FormatChecker. These rules cover synthetic fixtures only and grant no rights.
"""
from datetime import datetime
import re
from urllib.parse import urlsplit


def reserved_example_url(value):
    """Accept only byte-for-byte canonical reserved-host fixture URLs.

    urlsplit can silently remove ASCII control characters and empty delimiters,
    so compare its round trip with the original string before accepting.
    """
    if type(value) is not str:
        return False
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    # A URI path is slash-separated pchar segments; pchar includes only
    # unreserved, sub-delimiter, colon, at-sign, or complete percent triplets.
    if re.fullmatch(
            r"(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/]|%[0-9A-Fa-f]{2})*",
            parsed.path) is None:
        return False
    return (parsed.scheme == "https" and parsed.netloc == "example.invalid" and
            not parsed.query and not parsed.fragment and parsed.geturl() == value)


def valid_utc_timestamp(value):
    if type(value) is not str or re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?Z",
            value) is None:
        return False
    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return False
    return True


def fixture_dates_are_valid(value):
    """Inspect already-bounded JSON without allocating input-derived paths."""
    stack = [value]
    while stack:
        item = stack.pop()
        if type(item) is dict:
            for key, child in item.items():
                if key.endswith("_at") and not valid_utc_timestamp(child):
                    return False
                if type(child) is dict or type(child) is list:
                    stack.append(child)
        elif type(item) is list:
            stack.extend(item)
    return True


def fixture_errors(records, other_ids):
    """Check schema-valid records; other_ids must be distinct from their IDs."""
    errors = []
    all_ids = list(other_ids)
    for record in records:
        all_ids.append(record["id"])
        claim_paths = []
        for claim in record["claims"]:
            all_ids.append(claim["id"])
            claim_paths.append(claim["path"])
            if claim["evidence"]["verification"] == "independently_reproduced":
                errors.append(f"{claim['id']}: bootstrap claims cannot be independently reproduced")
            for source in claim["sources"]:
                if not reserved_example_url(source["url"]):
                    errors.append(f"{claim['id']}: examples require credential-free reserved source URLs")
        if len(set(claim_paths)) != len(claim_paths):
            errors.append(f"{record['id']}: duplicate claim path")
    if len(set(all_ids)) != len(all_ids):
        errors.append("duplicate fixture or claim identity")
    return errors
