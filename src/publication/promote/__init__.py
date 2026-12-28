"""Synthetic atomic channel promotion for CP-10.02 (draft proposal).

This is a rehearsal of the order of steps, not a publisher. It uploads
nothing anywhere, signs nothing and selects no key custody. Three decisions
belong to others and are explicit inputs, never defaults:

- signature verification (custody and verification semantics: D-011, open),
- approver authority (CP-08.02, not accepted),
- current rights for the channel (source-use decisions).

With no gate supplied, promotion cannot run. The in-memory store and its
"current pointer" are a test double. They do not decide the pointer or
mirror contract (D-012, open) and are not a consumer-facing alias.

Order of steps: check the packet, verify the signature, check hashes and
approvers and rights, upload immutable objects, then switch one conditional
pointer. Verification comes before any upload, so an unverified candidate
never becomes discoverable. A failed or raced promotion leaves the prior
release current.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
import threading
from typing import Any, Callable, Mapping

from src.security.input_controls import UnsafeJSONError, parse_untrusted_json

PACKET_VERSION = "promotion-packet-draft-0.1.0"
MANIFEST_VERSION = "promotion-manifest-draft-0.1.0"
_ID = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,250}\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z")
_MAX_OBJECTS = 64
_MAX_BYTES = 8_388_608
_PACKET_FIELDS = {"schema_version", "synthetic", "candidate_id", "manifest_sha256",
                  "channel", "requested_by", "approvers", "rights_decision_refs",
                  "expected_current", "sequence"}


class PromotionError(ValueError):
    """Malformed input. Fixed text only; submitted values are never echoed."""


class StoreError(RuntimeError):
    """A store write failed, for example an interrupted upload."""


@dataclass(frozen=True)
class Gates:
    """Decisions owned by others. Every field is required; there are no defaults.

    verify_signature(manifest_bytes, signature) -> bool
    approvers_authorized(approvers, channel) -> bool
    rights_active(rights_decision_refs, channel) -> bool
    Each must return exactly True. Any other value, or an exception, refuses.
    """
    verify_signature: Callable[[bytes, bytes], bool]
    approvers_authorized: Callable[[tuple, str], bool]
    rights_active: Callable[[tuple, str], bool]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _gate(call: Callable, *args: Any) -> bool:
    try:
        return call(*args) is True
    except Exception:  # a failing gate refuses; its message is not echoed
        return False


class SyntheticMemoryStore:
    """In-memory test double: immutable content-addressed objects and one
    conditional pointer per channel. Not a storage service."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._objects: dict[str, bytes] = {}
        self._pointers: dict[str, dict] = {}
        self._revoked: set[str] = set()

    def put_object(self, digest: str, body: bytes) -> None:
        if _sha256(body) != digest:
            raise StoreError("object bytes do not match their digest")
        with self._lock:
            self._objects.setdefault(digest, body)

    def has_object(self, digest: str) -> bool:
        with self._lock:
            return digest in self._objects

    def get_object(self, digest: str) -> bytes | None:
        with self._lock:
            return self._objects.get(digest)

    def current(self, channel: str) -> dict | None:
        with self._lock:
            pointer = self._pointers.get(channel)
            return dict(pointer) if pointer else None

    def mark_revoked(self, candidate_id: str) -> None:
        with self._lock:
            self._revoked.add(candidate_id)

    def is_revoked(self, candidate_id: str) -> bool:
        with self._lock:
            return candidate_id in self._revoked

    def compare_and_set(self, channel: str, expected: dict | None, new: dict) -> bool:
        """Switch the pointer only if it still equals `expected` and is not revoked."""
        return self.promote_pointer(channel, expected, new) == "promoted"

    def promote_pointer(self, channel: str, expected: dict | None, new: dict) -> str:
        """Atomically switch the channel pointer unless revoked or stale."""
        with self._lock:
            if new["candidate_id"] in self._revoked:
                return "candidate_revoked"
            if self._pointers.get(channel) != expected:
                return "stale_pointer"
            self._pointers[channel] = dict(new)
            return "promoted"


def _identifier(value: Any) -> str:
    if type(value) is not str or not _ID.fullmatch(value):
        raise PromotionError("expected a synthetic urn:pya:synthetic: identifier")
    return value


def _packet(value: Any) -> dict:
    if type(value) is not dict or len(value) != len(_PACKET_FIELDS):
        raise PromotionError("unexpected or missing packet fields")
    value = value.copy()
    if value.keys() != _PACKET_FIELDS:
        raise PromotionError("unexpected or missing packet fields")
    if value["schema_version"] != PACKET_VERSION or value["synthetic"] is not True:
        raise PromotionError("only synthetic packets of this version are accepted")
    for key in ("candidate_id", "channel", "requested_by"):
        _identifier(value[key])
    if type(value["manifest_sha256"]) is not str or not _DIGEST.fullmatch(value["manifest_sha256"]):
        raise PromotionError("expected a lowercase SHA-256 digest")
    for key in ("approvers", "rights_decision_refs"):
        items = value[key]
        if type(items) is not list or len(items) > 32:
            raise PromotionError("expected a bounded list of distinct identifiers")
        identifiers = tuple(items)
        if not 1 <= len(identifiers) <= 32 \
                or len({_identifier(item) for item in identifiers}) != len(identifiers):
            raise PromotionError("expected a bounded list of distinct identifiers")
        value[key] = identifiers
    if value["requested_by"] in value["approvers"]:
        raise PromotionError("the requester cannot approve their own promotion")
    sequence = value["sequence"]
    if type(sequence) is not int or not 1 <= sequence <= 2**31 - 1:
        raise PromotionError("expected a positive integer sequence")
    expected = value["expected_current"]
    if expected is not None:
        if type(expected) is not dict or len(expected) != 2:
            raise PromotionError("expected_current must be null or a candidate and sequence")
        expected = expected.copy()
        if expected.keys() != {"candidate_id", "sequence"}:
            raise PromotionError("expected_current must be null or a candidate and sequence")
        _identifier(expected["candidate_id"])
        if type(expected["sequence"]) is not int or expected["sequence"] < 1:
            raise PromotionError("expected a positive integer sequence")
        value["expected_current"] = expected
    return value


def read_manifest(manifest: bytes, candidate_id: str) -> list[dict]:
    """Parse a candidate manifest and return its object entries."""
    if type(manifest) is not bytes:
        raise PromotionError("manifest must be bytes")
    try:
        data = parse_untrusted_json(manifest, max_bytes=_MAX_BYTES, max_nodes=10_000)
    except UnsafeJSONError:
        data = None
    if type(data) is not dict or set(data) != {"schema_version", "synthetic", "candidate_id", "objects"} \
            or data["schema_version"] != MANIFEST_VERSION or data["synthetic"] is not True \
            or data["candidate_id"] != candidate_id:
        raise PromotionError("manifest is not a synthetic manifest for this candidate")
    entries = data["objects"]
    if type(entries) is not list or not 1 <= len(entries) <= _MAX_OBJECTS:
        raise PromotionError("expected a bounded object list")
    names = set()
    for entry in entries:
        if type(entry) is not dict or set(entry) != {"name", "sha256", "bytes"} \
                or type(entry["name"]) is not str or not _NAME.fullmatch(entry["name"]) \
                or type(entry["sha256"]) is not str or not _DIGEST.fullmatch(entry["sha256"]) \
                or type(entry["bytes"]) is not int or not 0 <= entry["bytes"] <= _MAX_BYTES \
                or entry["name"] in names:
            raise PromotionError("invalid manifest object entry")
        names.add(entry["name"])
    return entries


def _refuse(reason: str, packet: Mapping) -> dict:
    return {"outcome": "refused", "reason": reason, "channel": packet["channel"],
            "candidate_id": packet["candidate_id"], "synthetic": True}


def promote(store: SyntheticMemoryStore, packet: Mapping[str, Any], manifest: bytes,
            signature: bytes, objects: Mapping[str, bytes], gates: Gates) -> dict:
    """Promote one candidate to one channel, or refuse and change nothing visible.

    Malformed input raises PromotionError. A policy refusal returns a result
    with outcome "refused" and a fixed reason code. "promoted" means only that
    this synthetic store switched its pointer. It is not a release, a rights
    clearance or a consumer acceptance.
    """
    if type(gates) is not Gates:
        raise PromotionError("explicit gates are required")
    # Use the same captured inputs for verification and upload, even across callbacks.
    packet = _packet(packet)
    entries = read_manifest(manifest, packet["candidate_id"])
    if type(signature) is not bytes or type(objects) is not dict:
        raise PromotionError("signature and objects must be bytes")
    objects = objects.copy()
    if any(type(name) is not str or type(body) is not bytes for name, body in objects.items()):
        raise PromotionError("signature and objects must be bytes")
    channel, candidate = packet["channel"], packet["candidate_id"]
    # 1. Revoked, obsolete and stale-pointer checks before invoking any gate.
    current = store.current(channel)
    if store.is_revoked(candidate):
        return _refuse("candidate_revoked", packet)
    expected = packet["expected_current"]
    is_current_retry = (
        current is not None
        and current["candidate_id"] == candidate
        and current["manifest_sha256"] == packet["manifest_sha256"]
        and current["sequence"] == packet["sequence"]
        and (expected is None or expected["sequence"] < packet["sequence"])
    )
    if not is_current_retry:
        if current is not None and packet["sequence"] <= current["sequence"]:
            return _refuse("obsolete_sequence", packet)
        current_key = None if current is None else (current["candidate_id"], current["sequence"])
        expected_key = None if expected is None else (expected["candidate_id"], expected["sequence"])
        if current_key != expected_key:
            return _refuse("stale_pointer", packet)
    # 2. Hash and signature checks before anything is uploaded or acknowledged.
    if _sha256(manifest) != packet["manifest_sha256"]:
        return _refuse("manifest_hash_mismatch", packet)
    if not _gate(gates.verify_signature, manifest, signature):
        return _refuse("signature_not_verified", packet)
    if set(objects) != {e["name"] for e in entries}:
        return _refuse("object_set_mismatch", packet)
    for entry in entries:
        body = objects[entry["name"]]
        if len(body) != entry["bytes"] or _sha256(body) != entry["sha256"]:
            return _refuse("object_hash_mismatch", packet)
    # 3. Approvers and rights, evaluated now, not at request time.
    if not _gate(gates.approvers_authorized, packet["approvers"], channel):
        return _refuse("approvers_not_authorized", packet)
    if not _gate(gates.rights_active, packet["rights_decision_refs"], channel):
        return _refuse("rights_not_active", packet)
    if is_current_retry:
        latest = store.current(channel)
        if store.is_revoked(candidate):
            return _refuse("candidate_revoked", packet)
        if latest is None or latest["candidate_id"] != candidate \
                or latest["manifest_sha256"] != packet["manifest_sha256"] \
                or latest["sequence"] != packet["sequence"]:
            if latest is not None and packet["sequence"] <= latest["sequence"]:
                return _refuse("obsolete_sequence", packet)
            return _refuse("stale_pointer", packet)
        return {"outcome": "already_current", "reason": None, "channel": channel,
                "candidate_id": candidate, "synthetic": True}
    # 4. Upload immutable objects. None is discoverable until the pointer moves.
    try:
        for entry in entries:
            store.put_object(entry["sha256"], objects[entry["name"]])
        store.put_object(packet["manifest_sha256"], manifest)
        signature_digest = _sha256(signature)
        store.put_object(signature_digest, signature)
    except StoreError:
        return _refuse("upload_failed", packet)
    # 5. One conditional switch. A lost race or concurrent revocation changes nothing.
    pointer = {"candidate_id": candidate, "sequence": packet["sequence"],
               "manifest_sha256": packet["manifest_sha256"], "signature_sha256": signature_digest}
    outcome = store.promote_pointer(channel, current, pointer)
    if outcome != "promoted":
        return _refuse(outcome, packet)
    return {"outcome": "promoted", "reason": None, "channel": channel,
            "candidate_id": candidate, "synthetic": True}


def read_current(store: SyntheticMemoryStore, channel: str,
                 verify_signature: Callable[[bytes, bytes], bool]) -> dict:
    """Consumer-side check of what the channel points to.

    Returns the candidate, manifest and object bytes only if the current
    candidate is not revoked and the signature and every hash verify. A revoked
    candidate, and unsigned, corrupted or missing data, raise PromotionError.
    A consumer never falls back to an unverified or revoked object.
    """
    pointer = store.current(_identifier(channel))
    if pointer is None:
        raise PromotionError("channel has no current release")
    if store.is_revoked(pointer["candidate_id"]):
        raise PromotionError("current release is revoked")
    manifest = store.get_object(pointer["manifest_sha256"])
    signature = store.get_object(pointer["signature_sha256"])
    if manifest is None or signature is None or _sha256(manifest) != pointer["manifest_sha256"] \
            or _sha256(signature) != pointer["signature_sha256"]:
        raise PromotionError("current release is missing or corrupted")
    if not _gate(verify_signature, manifest, signature):
        raise PromotionError("current release signature did not verify")
    bodies = {}
    for entry in read_manifest(manifest, pointer["candidate_id"]):
        body = store.get_object(entry["sha256"])
        if body is None or len(body) != entry["bytes"] or _sha256(body) != entry["sha256"]:
            raise PromotionError("current release is missing or corrupted")
        bodies[entry["name"]] = body
    return {"candidate_id": pointer["candidate_id"], "sequence": pointer["sequence"],
            "manifest": manifest, "objects": bodies}
