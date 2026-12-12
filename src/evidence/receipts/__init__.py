"""Synthetic, offline evidence receipt checks for CP-06.03.

Every string field in the schema is a synthetic ID, hex digest, date or enum,
so free text, URLs, credentials and previews cannot be carried at all.
A receipt names the research commit, artifact hashes, observation IDs and the
access path. It never holds restricted content. This module verifies the exact
bytes of artifacts that are supplied, marks missing or expired evidence as
such, and builds a public projection that withholds hashes for protected
artifacts and those marked for redaction. It does not fetch, store,
authenticate custody or grant any right. The access path
"unknown" is the fail-closed default: a pointer or mirror choice (decision
D-012) is not made here. Error text is fixed and never contains submitted data.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schemas" / "evidence-receipt.schema.json"
_DATE_FORMAT = FormatChecker(formats=("date",))


class ReceiptError(ValueError):
    """Fixed diagnostics only: never embed untrusted data or schema paths."""


def validate_receipt(receipt: dict) -> None:
    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    if not Draft202012Validator(schema, format_checker=_DATE_FORMAT).is_valid(receipt):
        raise ReceiptError("invalid synthetic evidence receipt")
    ids = [a["artifact_id"] for a in receipt["artifacts"]]
    if len(ids) != len(set(ids)):
        raise ReceiptError("duplicate artifact identity")
    for a in receipt["artifacts"]:
        ret = a["retention"]
        if (ret["status"] == "retained") != ("allowed_until" in ret):
            raise ReceiptError("retention status and allowed_until disagree")
        if a["visibility"] == "protected" and receipt["access_path"] in ("unknown", "none") \
                and ret["status"] == "retained":
            raise ReceiptError("retained protected artifact needs a permitted access path")


def verify_receipt(receipt: dict, supplied: dict, as_of: str) -> dict:
    """Check supplied bytes against the receipt. Returns a per-artifact result.

    supplied maps artifact_id to bytes. as_of is an explicit YYYY-MM-DD date;
    no clock is read. Results: verified, hash_mismatch, size_mismatch,
    expired, unavailable, not_retained or not_supplied. Content is never
    echoed. Missing evidence is reported, never reconstructed.
    """
    validate_receipt(receipt)
    if not isinstance(as_of, str) or not _DATE_FORMAT.conforms(as_of, "date"):
        raise ReceiptError("invalid as_of date")
    if not isinstance(supplied, dict) or any(type(v) is not bytes for v in supplied.values()):
        raise ReceiptError("supplied artifacts must be bytes")
    known = {a["artifact_id"] for a in receipt["artifacts"]}
    if set(supplied) - known:
        raise ReceiptError("supplied artifact not in receipt")
    results = {}
    for a in receipt["artifacts"]:
        ret, aid = a["retention"], a["artifact_id"]
        if ret["status"] != "retained":
            results[aid] = ret["status"]
        elif as_of > ret["allowed_until"]:
            results[aid] = "expired"
        elif aid not in supplied:
            results[aid] = "not_supplied"
        elif len(supplied[aid]) != a["size_bytes"]:
            results[aid] = "size_mismatch"
        elif hashlib.sha256(supplied[aid]).hexdigest() != a["sha256"]:
            results[aid] = "hash_mismatch"
        else:
            results[aid] = "verified"
    return {"receipt_id": receipt["receipt_id"], "research_commit": receipt["research_commit"],
            "as_of": as_of, "artifacts": results,
            "complete": all(v == "verified" for v in results.values()),
            "synthetic": True, "publication_eligible": False, "rights_cleared": False}


def public_projection(receipt: dict) -> dict:
    """Audit view with no restricted detail.

    Protected artifacts and artifacts marked for redaction show only their
    opaque ID, visibility and retention status. The hash of a small or
    guessable input can reveal it. Observation IDs and the access path stay.
    """
    validate_receipt(receipt)
    artifacts = []
    for a in receipt["artifacts"]:
        item = {"artifact_id": a["artifact_id"], "visibility": a["visibility"],
                "retention_status": a["retention"]["status"]}
        if a["visibility"] != "protected" and not a["retention"]["redaction_required"]:
            item.update(sha256=a["sha256"], size_bytes=a["size_bytes"])
        artifacts.append(item)
    return {"synthetic": True, "publication_eligible": False, "receipt_id": receipt["receipt_id"],
            "research_commit": receipt["research_commit"], "access_path": receipt["access_path"],
            "observation_ids": list(receipt["observation_ids"]), "artifacts": artifacts}
