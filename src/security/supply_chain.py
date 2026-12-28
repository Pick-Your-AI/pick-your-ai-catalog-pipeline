"""Offline, synthetic-only supply-chain and release-integrity checks (CP-13.03 draft).

This module verifies pinned dependency manifests, SHA-pinned GitHub Actions
workflow references, synthetic provenance envelopes, and synthetic key
lifecycle/compromise drills. It holds NO real key material, performs NO live
signing, fetches NO packages, and does not certify production builds (see
decision D-011).
"""
from __future__ import annotations

import hashlib
import re

_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_GIT_SHA = re.compile(r"[0-9a-f]{40}\Z")
_SYNTHETIC_ID = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]*\Z")
_PINNED_REQ = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9][A-Za-z0-9.+_-]*\Z")
_USES_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)")

VALID_KEY_STATES = frozenset({"active", "rotated", "compromised", "revoked"})


class SupplyChainError(ValueError):
    """Fixed categorical error; never interpolates untrusted inputs."""


def verify_dependency_pins(
    requirements_text: str,
    expected_hashes: dict[str, str] | None = None,
) -> list[dict]:
    """Verify every non-comment requirement line uses exact == pinning (no ranges/VCS).

    If expected_hashes is supplied, every pinned package must have an exact
    lowercase 64-hex SHA-256 entry matching expected_hashes[pkg_lower].
    """
    if type(requirements_text) is not str:
        raise SupplyChainError("invalid requirements text")
    pinned: list[dict] = []
    seen: set[str] = set()
    for raw_line in requirements_text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("-") or "://" in line or "git+" in line:
            raise SupplyChainError("unpinned or external requirement rejected")
        if _PINNED_REQ.fullmatch(line) is None:
            raise SupplyChainError("unpinned or external requirement rejected")
        pkg, version = line.split("==", 1)
        key = pkg.lower()
        if key in seen:
            raise SupplyChainError("duplicate pinned requirement")
        seen.add(key)
        entry = {"package": pkg, "version": version}
        if expected_hashes is not None:
            digest = expected_hashes.get(key)
            if type(digest) is not str or _SHA256.fullmatch(digest) is None:
                raise SupplyChainError("missing or invalid dependency hash")
            entry["sha256"] = digest
        pinned.append(entry)
    if not pinned:
        raise SupplyChainError("empty dependency manifest")
    if expected_hashes is not None and set(expected_hashes) - seen:
        raise SupplyChainError("unexpected dependency hash entry")
    return pinned


def verify_workflow_action_pins(workflow_text: str) -> list[str]:
    """Verify every GitHub Actions `uses:` reference is pinned to a 40-hex commit SHA."""
    if type(workflow_text) is not str:
        raise SupplyChainError("invalid workflow text")
    actions: list[str] = []
    for line in workflow_text.splitlines():
        match = _USES_RE.match(line)
        if not match:
            continue
        target = match.group(1)
        if "@" not in target:
            raise SupplyChainError("unpinned workflow action")
        action, ref = target.rsplit("@", 1)
        if not action or _GIT_SHA.fullmatch(ref) is None:
            raise SupplyChainError("workflow action not sha-pinned")
        actions.append(target)
    if not actions:
        raise SupplyChainError("no workflow actions found")
    return actions


def verify_release_provenance(
    provenance: dict,
    artifact_bytes: bytes,
    key_registry: list[dict],
) -> dict:
    """Verify synthetic release provenance, artifact digest, role separation, and key state."""
    if type(provenance) is not dict or type(artifact_bytes) is not bytes or type(key_registry) is not list:
        raise SupplyChainError("invalid provenance inputs")
    if provenance.get("synthetic") is not True or provenance.get("production_eligible") is not False:
        raise SupplyChainError("synthetic boundary required")
    for field in ("release_id", "builder_id", "signer_id", "reviewer_id", "key_id"):
        val = provenance.get(field)
        if type(val) is not str or _SYNTHETIC_ID.fullmatch(val) is None:
            raise SupplyChainError("invalid synthetic provenance identifier")
    if len({provenance["builder_id"], provenance["signer_id"], provenance["reviewer_id"]}) != 3:
        raise SupplyChainError("separation of duties violated")
    expected_sha = provenance.get("artifact_sha256")
    if type(expected_sha) is not str or _SHA256.fullmatch(expected_sha) is None:
        raise SupplyChainError("invalid artifact digest")
    actual_sha = hashlib.sha256(artifact_bytes).hexdigest()
    if actual_sha != expected_sha:
        raise SupplyChainError("artifact digest mismatch")

    keys_by_id = {}
    for entry in key_registry:
        if type(entry) is not dict:
            raise SupplyChainError("invalid key registry entry")
        kid = entry.get("key_id")
        state = entry.get("state")
        if type(kid) is not str or _SYNTHETIC_ID.fullmatch(kid) is None or kid in keys_by_id:
            raise SupplyChainError("invalid or duplicate key id")
        if state not in VALID_KEY_STATES:
            raise SupplyChainError("invalid key state")
        if any(secret_key in entry for secret_key in ("private_key", "pem", "secret", "signing_material")):
            raise SupplyChainError("real key material forbidden")
        keys_by_id[kid] = entry

    key_entry = keys_by_id.get(provenance["key_id"])
    if key_entry is None:
        raise SupplyChainError("unknown signing key")
    if key_entry["state"] != "active":
        raise SupplyChainError("signing key not active")

    return {
        "verified": True,
        "synthetic": True,
        "production_eligible": False,
        "release_id": provenance["release_id"],
        "artifact_sha256": actual_sha,
        "key_id": provenance["key_id"],
    }


def evaluate_key_compromise_drill(key_registry: list[dict], provenance_list: list[dict]) -> dict:
    """Identify synthetic releases invalidated by compromised or revoked synthetic keys."""
    if type(key_registry) is not list or type(provenance_list) is not list:
        raise SupplyChainError("invalid compromise drill inputs")
    states = {}
    for entry in key_registry:
        if type(entry) is not dict or entry.get("state") not in VALID_KEY_STATES:
            raise SupplyChainError("invalid key entry")
        kid = entry.get("key_id")
        if type(kid) is not str or _SYNTHETIC_ID.fullmatch(kid) is None:
            raise SupplyChainError("invalid key id")
        states[kid] = entry["state"]

    invalidated: list[str] = []
    retained: list[str] = []
    for prov in provenance_list:
        if type(prov) is not dict:
            raise SupplyChainError("invalid provenance record")
        rid = prov.get("release_id")
        kid = prov.get("key_id")
        if type(rid) is not str or _SYNTHETIC_ID.fullmatch(rid) is None:
            raise SupplyChainError("invalid release id")
        state = states.get(kid, "revoked")
        if state in ("compromised", "revoked", "rotated"):
            invalidated.append(rid)
        else:
            retained.append(rid)
    return {
        "synthetic": True,
        "production_eligible": False,
        "invalidated_releases": sorted(invalidated),
        "retained_releases": sorted(retained),
        "re_signing_required": bool(invalidated),
    }
