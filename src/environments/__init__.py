"""Offline synthetic environment-configuration checks (CP-14.02 T1).

This module checks a proposed, synthetic environment configuration. It is NOT
a deployment tool, a worker runtime, a secret store or an operating decision.
It opens no network connection, reads no environment variable and selects no
host, provider or budget.

Rules:

- The environment is always explicit. There is no default and no implicit
  production target.
- A production configuration is always refused. D-010 (worker runtime and
  placement) and D-015 (production operational acceptance) are awaiting
  decision. This draft unconditionally refuses production and has no path
  that accepts it.
- Development, test and staging accept only the synthetic data class, so
  restricted data cannot enter a test artifact through this contract.
- Endpoints use the reserved ``.invalid`` domain and are scoped to their own
  environment. Identities and secrets are references only, scoped to their own
  environment, with one separate identity for each role.
- A quota is a proposal with a positive limit, or an explicit unknown with a
  reason. Zero, null and "approved" are refused: no budget authority has
  accepted a value.

Error messages are constant. They never repeat a submitted value.
"""

from __future__ import annotations

from itertools import islice
import re
from typing import Any, Iterable, Mapping
from urllib.parse import urlsplit

from src.security.input_controls import UnsafeJSONError, parse_untrusted_json

CONFIG_VERSION = "environment-config-draft-0.1.0"
ENVIRONMENTS = ("development", "test", "staging", "production")
NON_PRODUCTION = frozenset({"development", "test", "staging"})
DATA_CLASSES = frozenset({"synthetic", "public_artifact", "restricted_observation"})
NON_PRODUCTION_DATA_CLASSES = frozenset({"synthetic"})
ROLES = frozenset({"acquisition", "review", "release_promotion", "consumer_delivery"})
OPEN_DECISIONS = ("D-010", "D-015")

_FIELDS = frozenset({
    "schema_version", "synthetic", "environment", "endpoints", "identities",
    "quotas", "data_classes",
})
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_UNIT = re.compile(r"^[a-z][a-z0-9_/]{0,63}$")
_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_PATH = re.compile(r"^(/[A-Za-z0-9._~-]+)*/?$")
_MAX_ENTRIES = 64
_MAX_REASON = 200


class EnvironmentConfigError(ValueError):
    """Invalid or unsupported synthetic environment configuration (fail closed)."""


class ProductionNotAuthorized(EnvironmentConfigError):
    """Production is refused while D-010 and D-015 are awaiting decision."""


def _fail(message: str) -> None:
    raise EnvironmentConfigError(message) from None


def _ref(env: str, kind: str) -> re.Pattern[str]:
    return re.compile(rf"^urn:pya:synthetic:{kind}:{env}:[a-z0-9][a-z0-9._-]{{0,63}}$")


def _check_endpoint(value: Any, env: str) -> tuple[str, str, str]:
    if type(value) is not str or len(value) > 256:
        _fail("endpoints: each value must be a short string")
    if any(ord(c) <= 0x20 or ord(c) == 0x7F or c.isspace() for c in value):
        _fail("endpoints: unparseable locator")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        port = None
        parts = None
    if parts is None:
        _fail("endpoints: unparseable locator")
    if parts.scheme != "https":
        _fail("endpoints: https locator required")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        _fail("endpoints: credentials in a locator are refused")
    if port is not None or parts.query or parts.fragment or "?" in value or "#" in value:
        _fail("endpoints: port, query and fragment are refused")
    host = parts.hostname or ""
    if host != parts.netloc or not host.endswith(f".{env}.invalid"):
        _fail("endpoints: host must be under the environment's reserved .invalid domain")
    labels = host.split(".")
    if len(labels) < 3 or not all(_LABEL.fullmatch(label) for label in labels):
        _fail("endpoints: invalid host label")
    if not _PATH.fullmatch(parts.path) or any(seg in (".", "..") for seg in parts.path.split("/")):
        _fail("endpoints: invalid path")
    return (parts.scheme, host, parts.path or "/")


def _check_quota(value: Any) -> None:
    if type(value) is not dict:
        _fail("quotas: each entry must be an object")
    status = value.get("status")
    if status == "proposed":
        if value.keys() != {"status", "limit", "unit"}:
            _fail("quotas: proposed entry needs exactly status, limit and unit")
        limit = value["limit"]
        if type(limit) is not int or limit < 1:
            _fail("quotas: proposed limit must be a positive integer")
        if type(value["unit"]) is not str or not _UNIT.fullmatch(value["unit"]):
            _fail("quotas: invalid unit")
    elif status == "unknown":
        if value.keys() != {"status", "reason"}:
            _fail("quotas: unknown entry needs exactly status and reason")
        reason = value["reason"]
        if type(reason) is not str or not reason.strip() or len(reason) > _MAX_REASON:
            _fail("quotas: unknown entry needs a short non-empty reason")
    else:
        _fail("quotas: status must be proposed or unknown; no budget is accepted")


def validate_environment_config(config: Any) -> dict[str, Any]:
    """Check one synthetic configuration and return a small summary.

    Raises ``ProductionNotAuthorized`` for every production configuration and
    ``EnvironmentConfigError`` for every other violation.
    """
    if type(config) is not dict:
        _fail("configuration must be a plain object")
    if type(config.get("environment")) is str and config.get("environment") == "production":
        raise ProductionNotAuthorized(
            "production: unconditionally refused in this draft while D-010 and D-015 are awaiting decision"
        )
    if config.keys() != _FIELDS:
        _fail("configuration: missing or extra keys")
    if config["schema_version"] != CONFIG_VERSION or config["synthetic"] is not True:
        _fail("configuration must be explicitly draft and synthetic")
    env = config["environment"]
    if type(env) is not str or env not in ENVIRONMENTS:
        _fail("environment: explicit development, test, staging or production required")

    endpoints = config["endpoints"]
    if type(endpoints) is not dict or not 1 <= len(endpoints) <= _MAX_ENTRIES:
        _fail("endpoints: non-empty bounded object required")
    seen_locators = set()
    for name, value in endpoints.items():
        if type(name) is not str or not _NAME.fullmatch(name):
            _fail("endpoints: invalid name")
        locator = _check_endpoint(value, env)
        if locator in seen_locators:
            _fail("endpoints: each name needs its own locator")
        seen_locators.add(locator)

    identities = config["identities"]
    if type(identities) is not dict or identities.keys() != ROLES:
        _fail("identities: exactly one entry for each role required")
    identity_ref, secret_ref = _ref(env, "identity"), _ref(env, "secret")
    seen_refs = set()
    for entry in identities.values():
        if type(entry) is not dict or entry.keys() != {"identity_ref", "secret_ref"}:
            _fail("identities: each role needs exactly identity_ref and secret_ref")
        if type(entry["identity_ref"]) is not str or not identity_ref.fullmatch(entry["identity_ref"]):
            _fail("identities: identity_ref must be a synthetic reference for this environment")
        if type(entry["secret_ref"]) is not str or not secret_ref.fullmatch(entry["secret_ref"]):
            _fail("identities: secret_ref must be a synthetic reference for this environment")
        for ref in (entry["identity_ref"], entry["secret_ref"]):
            if ref in seen_refs:
                _fail("identities: roles must not share an identity or secret")
            seen_refs.add(ref)

    quotas = config["quotas"]
    if type(quotas) is not dict or not 1 <= len(quotas) <= _MAX_ENTRIES:
        _fail("quotas: non-empty bounded object required")
    for name, value in quotas.items():
        if type(name) is not str or not _NAME.fullmatch(name):
            _fail("quotas: invalid name")
        _check_quota(value)

    classes = config["data_classes"]
    if type(classes) is not list or not classes or len(classes) != len(set(map(repr, classes))):
        _fail("data_classes: non-empty list of unique values required")
    if not all(type(item) is str and item in DATA_CLASSES for item in classes):
        _fail("data_classes: unknown data class")
    if not set(classes) <= NON_PRODUCTION_DATA_CLASSES:
        _fail("data_classes: non-production environments accept only synthetic data")

    return {
        "synthetic": True,
        "environment": env,
        "endpoints": sorted(endpoints),
        "roles": sorted(identities),
        "quotas_unknown": sorted(k for k, v in quotas.items() if v["status"] == "unknown"),
        "production": "refused",
        "open_decisions": list(OPEN_DECISIONS),
    }


def load_environment_config(payload: bytes | str) -> dict[str, Any]:
    """Parse untrusted JSON bytes with the bounded parser, then validate."""
    try:
        config = parse_untrusted_json(payload, max_bytes=65_536, max_depth=8, max_nodes=2_000)
    except UnsafeJSONError:
        config = None
    if config is None:
        _fail("configuration: unsafe or malformed JSON")
    return validate_environment_config(config)


def check_isolation(configs: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Validate a set of configurations and check that they stay separate.

    Each environment may appear once. Every endpoint host, identity and secret
    reference is scoped to its own environment by ``validate_environment_config``,
    so two valid configurations cannot share one. Production is always refused.
    """
    items = list(islice(configs, len(ENVIRONMENTS) + 1))
    if not items or len(items) > len(ENVIRONMENTS):
        _fail("isolation: one to four configurations required")
    envs = [validate_environment_config(item)["environment"] for item in items]
    if len(set(envs)) != len(envs):
        _fail("isolation: each environment may appear only once")
    return {
        "synthetic": True,
        "environments": sorted(envs),
        "production": "refused",
        "open_decisions": list(OPEN_DECISIONS),
    }
