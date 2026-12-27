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
    """Messages are fixed, categorical text; no submitted value is interpolated into them."""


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
    policy = check_policy(policy)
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
    """Return an allow decision or raise. Request: grant_id, action, environment, adapter_id (optional).

    Separation of duties is checked only over the grants supplied in this one call
    that are live at ``now`` (not revoked, not expired, already issued). Every
    supplied grant is still validated. This module holds no principal store, so it
    cannot see grants that a caller leaves out of the call, and the role pairs have
    no environment dimension. Enforcement across requests and across environments
    is undecided [gap].
    """
    policy = check_policy(policy if policy is not None else DEFAULT_POLICY)
    if not isinstance(request, dict) or not isinstance(grants, list):
        raise AuthorizationError("denied")
    when = _time(now)
    seen = {}
    for g in grants:
        check_grant(g, policy)
        if g["grant_id"] in seen:
            raise AuthorizationError("duplicate grant")
        seen[g["grant_id"]] = g
    roles_by_principal: dict = {}
    for g in seen.values():
        if g["grant_id"] in revoked or not _time(g["issued_at"]) <= when < _time(g["expires_at"]):
            continue
        roles_by_principal.setdefault(g["principal_id"], set()).add(g["role"])
    for roles in roles_by_principal.values():
        if any(pair <= roles for pair in INCOMPATIBLE):
            raise AuthorizationError("incompatible roles for one principal")
    grant_id = request.get("grant_id")
    action = request.get("action")
    if type(grant_id) is not str or type(action) is not str:
        raise AuthorizationError("denied")
    grant = seen.get(grant_id)
    if grant is None or grant["grant_id"] in revoked or action in NEVER_GRANTED:
        raise AuthorizationError("denied")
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


_SENSITIVE = r"(?:authorization|cookie|token|secret|password|api[-_]?key|signature|credential)"
_SENSITIVE_KEY = re.compile("(?i)" + _SENSITIVE)
# Only a signed URL sets group 1. Plain words and other URLs match too, so that the search moves past them.
# Trying again from every letter inside them took quadratic time.
_SIGNED_URL = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*(?:://"
                         r"(?:[^\s\"']*[?&](x-amz-signature|signature|sig|token|access_token|key)=)?[^\s\"']*)?")
# RFC 3986 authority userinfo ("scheme://<userinfo>@host"); stops before path, query, fragment or delimiters.
_USERINFO_URL = re.compile(r"(?i)(?<![A-Za-z0-9])([a-z][a-z0-9+.-]{0,63}://)([^\s/\\?#'\"<>`]+)@")
# "scheme://user:pa/ss@host": an unencoded delimiter in the password hides its "@" from the pattern above.
# Digits or a delimiter right after the colon read as a port, so "https://host:8443/@handle" is left alone.
_RAW_PASSWORD_URL = re.compile(
    r"(?i)(?<![A-Za-z0-9])([a-z][a-z0-9+.-]{0,63}://)[^\s/?#'\"<>`@:\[]*:"
    r"(?![0-9]{1,5}\b|[\s/\\?#'\"<>`])[^\r\n@]{1,256}@(?:\S*@)?")
_BEARER = re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]+")
# "Name: value" where the name contains a sensitive word; the rest of the line is masked. The lookahead finds the
# word once. Trying every place it occurs in a long name took quadratic time.
_HEADER_LINE = re.compile(r"(?i)(?<![A-Za-z0-9_-])((?=[A-Za-z0-9_-]*" + _SENSITIVE + r")[A-Za-z0-9_-]+[ \t]*:)[^\r\n]*")
# "name=value" (query string or form body, scheme optional) where the name contains a sensitive word.
_PARAM = re.compile(r"(?i)(?<![A-Za-z0-9_.-])((?=[A-Za-z0-9_.-]*" + _SENSITIVE + r")[A-Za-z0-9_.-]+=)[^&;\s\"'#]*")
REDACTED = "[redacted]"


def _redact_text(value: str, depth: int) -> str:
    stripped = value.strip()
    if (stripped[:1], stripped[-1:]) in (("{", "}"), ("[", "]")):
        parsed, too_deep = None, False
        try:
            parsed = json.loads(stripped)
        except RecursionError:
            too_deep = True
        except ValueError:
            pass
        # Raise outside the handler so __cause__ and __context__ remain None.
        if too_deep:
            raise AuthorizationError("telemetry too deep")
        if isinstance(parsed, (dict, list)):
            return json.dumps(redact(parsed, depth + 1))
    value = _SIGNED_URL.sub(lambda m: REDACTED if m.group(1) else m.group(), value)
    value = _USERINFO_URL.sub(lambda m: m.group(1) + REDACTED + "@", value)
    value = _HEADER_LINE.sub(lambda m: m.group(1) + " " + REDACTED, value)
    value = _PARAM.sub(lambda m: m.group(1) + REDACTED, value)
    value = _BEARER.sub(REDACTED, value)
    # Last, because this match can span other text. Earlier, it could swallow a name and leave part of its value visible.
    return _RAW_PASSWORD_URL.sub(lambda m: m.group(1) + REDACTED + "@", value)


def redact(value: object, _depth: int = 0) -> object:
    """Return a copy of telemetry with known credential shapes masked.

    Covered: dict keys whose name contains a sensitive word (whole value masked);
    in strings, ``Name: value`` header lines and ``name=value`` parameters whose name
    contains the same words, bearer/basic text, URL userinfo credentials, signed URLs,
    and strings that parse as a JSON object or array (redacted and re-encoded). Not
    covered: other encodings (for example base64 or XML), quoted non-JSON key/value
    text, sensitive values that do not follow a sensitive name, and URL credentials
    whose unencoded delimiters read as a host, port or path (``https://user:12/34@host``).
    This is a draft filter for synthetic fixtures, not proof that real telemetry is safe.
    """
    if _depth > 16:
        raise AuthorizationError("telemetry too deep")
    if isinstance(value, dict):
        return {k: REDACTED if isinstance(k, str) and _SENSITIVE_KEY.search(k) else redact(v, _depth + 1)
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, _depth + 1) for v in value]
    if isinstance(value, str):
        return _redact_text(value, _depth)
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
