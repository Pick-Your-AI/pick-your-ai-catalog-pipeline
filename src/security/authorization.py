"""Synthetic-only service role authorization (CP-13.01 draft).

Deny by default. This module performs no I/O, holds no secret, issues no
credential, verifies no real identity and signs nothing. It checks a caller's
request against a fixed role policy and short-lived grant records. Signing key
custody (D-011) and worker runtime (D-010) are undecided and are not modeled.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).resolve().parents[2] / "schemas" / "service-role.schema.json"
_INSTANT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")

# Roles that must never be held by one principal (separation of duties).
INCOMPATIBLE = (frozenset({"connector", "reviewer"}), frozenset({"connector", "signer"}),
                frozenset({"reviewer", "signer"}), frozenset({"delivery", "reviewer"}),
                frozenset({"delivery", "signer"}), frozenset({"delivery", "connector"}))
# Actions no role may ever hold, whatever a policy file says.
NEVER_GRANTED = frozenset({"research_authority.write", "release.publish"})
DEFAULT_POLICY = {
    "schema_version": "0.1-draft", "synthetic": True, "production_eligible": False, "max_grant_seconds": 3600,
    "roles": {
        "connector": {"actions": ["observation.write", "secret.use"]},
        "scheduler": {"actions": ["job.enqueue"]},
        "reviewer": {"actions": ["review.decide", "restricted_observation.read"]},
        "signer": {"actions": ["release.sign"]},
        "delivery": {"actions": ["artifact.read_public"]},
    },
}


class AuthorizationError(ValueError):
    """Untrusted data is never interpolated into a message."""


def _time(value: object) -> datetime:
    if not isinstance(value, str) or _INSTANT.fullmatch(value) is None:
        raise AuthorizationError("invalid instant")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise AuthorizationError("invalid instant") from None


def check_policy(policy: object) -> dict:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    if not Draft202012Validator(schema).is_valid(policy):
        raise AuthorizationError("invalid synthetic role policy")
    return policy


def check_grant(grant: object, policy: dict) -> dict:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator = Draft202012Validator({**schema, "$ref": "#/$defs/grant"})
    if not validator.is_valid(grant):
        raise AuthorizationError("invalid synthetic grant")
    issued, expires = _time(grant["issued_at"]), _time(grant["expires_at"])
    if not 0 < (expires - issued).total_seconds() <= policy["max_grant_seconds"]:
        raise AuthorizationError("grant lifetime outside policy")
    if grant["role"] == "connector" and "adapter_id" not in grant:
        raise AuthorizationError("connector grant needs an adapter binding")
    if grant["role"] != "connector" and "adapter_id" in grant:
        raise AuthorizationError("only a connector grant binds an adapter")
    return grant


def authorize(request: dict, grants: list, *, now: str, policy: dict | None = None,
              revoked: frozenset = frozenset()) -> dict:
    """Return an allow decision or raise. Request: grant_id, action, environment, adapter_id (optional)."""
    policy = check_policy(policy if policy is not None else DEFAULT_POLICY)
    if not isinstance(request, dict) or not isinstance(grants, list):
        raise AuthorizationError("denied")
    seen = {}
    for g in grants:
        check_grant(g, policy)
        if g["grant_id"] in seen:
            raise AuthorizationError("duplicate grant")
        seen[g["grant_id"]] = g
    roles_by_principal: dict = {}
    for g in seen.values():
        roles_by_principal.setdefault(g["principal_id"], set()).add(g["role"])
    for roles in roles_by_principal.values():
        if any(pair <= roles for pair in INCOMPATIBLE):
            raise AuthorizationError("incompatible roles for one principal")
    grant = seen.get(request.get("grant_id"))
    action = request.get("action")
    if grant is None or grant["grant_id"] in revoked or action in NEVER_GRANTED:
        raise AuthorizationError("denied")
    when = _time(now)
    if not _time(grant["issued_at"]) <= when < _time(grant["expires_at"]):
        raise AuthorizationError("denied")
    if request.get("environment") != grant["environment"]:
        raise AuthorizationError("denied")
    if action not in policy["roles"][grant["role"]]["actions"]:
        raise AuthorizationError("denied")
    if action == "secret.use" and request.get("adapter_id") != grant.get("adapter_id"):
        raise AuthorizationError("denied")
    return {"allowed": True, "principal_id": grant["principal_id"], "grant_id": grant["grant_id"],
            "role": grant["role"], "action": action, "production_eligible": False}


_SENSITIVE_KEY = re.compile(r"(?i)(authorization|cookie|token|secret|password|api[-_]?key|signature|credential)")
_SIGNED_URL = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s\"']*[?&](?:x-amz-signature|signature|sig|token|access_token|key)=[^\s\"']*")
_BEARER = re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]+")
REDACTED = "[redacted]"


def redact(value: object, _depth: int = 0) -> object:
    """Return a copy of telemetry with sensitive keys, bearer text and signed URLs masked."""
    if _depth > 16:
        raise AuthorizationError("telemetry too deep")
    if isinstance(value, dict):
        return {k: REDACTED if isinstance(k, str) and _SENSITIVE_KEY.search(k) else redact(v, _depth + 1)
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, _depth + 1) for v in value]
    if isinstance(value, str):
        return _BEARER.sub(REDACTED, _SIGNED_URL.sub(REDACTED, value))
    return value


def rotate(old: dict, new: dict, policy: dict | None = None) -> dict:
    """A rotation keeps principal, role, environment and adapter; only the grant and its times change."""
    policy = check_policy(policy if policy is not None else DEFAULT_POLICY)
    check_grant(old, policy)
    check_grant(new, policy)
    same = all(old.get(k) == new.get(k) for k in ("principal_id", "role", "environment", "adapter_id"))
    if not same or old["grant_id"] == new["grant_id"]:
        raise AuthorizationError("rotation must keep identity binding and change the grant")
    return {"principal_id": new["principal_id"], "revoke": old["grant_id"], "activate": new["grant_id"]}
