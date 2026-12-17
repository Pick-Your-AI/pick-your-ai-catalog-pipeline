"""Offline response classification for synthetic evidence-link fixtures (CP191-B, #193).

Not a fetcher, scheduler, rights decision, incident queue or claim assessment.
Every probe goes through an injected ``FixtureTransport`` that only replays
recorded fictional responses: there is no live adapter, no socket, no clock and
no target discovery. A response receipt states at most a fixture's reachability
at ``checked_at``; it never confirms a claim, and a changed digest is routed to
change review (#54) instead of being accepted.
"""

from __future__ import annotations

import copy
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

SCHEMA_VERSION = "link-response-draft-0.1.0"

RESULTS = frozenset({
    "reachable", "moved", "denied", "rate_limited", "unavailable", "timeout",
    "absent", "needs_review", "policy_hold",
})
REASONS = frozenset({
    "ok", "permanent_redirect", "not_enrolled", "head_rejected_no_fallback",
    "disallowed_destination", "redirect_without_location", "redirect_budget_exceeded",
    "redirect_loop", "unexpected_status", "response_too_large", "login_page", "soft_404",
    "access_denied", "not_found", "gone", "retry_after_exceeds_budget",
    "retry_budget_exhausted",
})
RECEIPT_KEYS = frozenset({
    "schema_version", "synthetic", "publication_eligible", "claim_confirmed",
    "observation_id", "checked_at", "url", "result", "reason", "http_status",
    "redirect_destination", "redirect_hops", "query_redacted", "get_fallback_used",
    "attempts", "retries_used", "retry_eligible", "retry_after_seconds",
    "change_review_required", "recovered",
})

_ID = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]{0,140}")
_PATH = re.compile(r"/[A-Za-z0-9._~/-]{1,170}")
_TARGET = re.compile(r"https://example\.invalid/[A-Za-z0-9._~/-]{1,170}")
_PREFIX = re.compile(r"https://example\.invalid/(?:[A-Za-z0-9._~-]+/){0,16}")
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_RETRY_AFTER = re.compile(r"[0-9]{1,6}")

_LIMITS = {
    "max_redirects": (0, 10),
    "max_retries": (0, 5),
    "max_retry_after_seconds": (0, 86_400),
    "max_response_bytes": (1, 10_485_760),
    "timeout_seconds": (1, 120),
}
_CONFIG_KEYS = frozenset(_LIMITS) | {"allow_get_fallback", "allowed_destinations"}
_MAX_DESTINATIONS = 32
_ENROLLED = "fixture_only"

_METHODS = frozenset({"HEAD", "GET"})
_RESPONSE_KEYS = frozenset({"status", "headers", "body_bytes", "text", "sha256", "timeout"})
_HEADER_KEYS = frozenset({"location", "retry-after"})
_MAX_SCRIPT_ENTRIES = 64
_MAX_RESPONSES_PER_ENTRY = 16
_MAX_TEXT = 2048
_MAX_LOCATION = 2048

_PERMANENT = frozenset({301, 308})
_TEMPORARY = frozenset({302, 303, 307})
_HEAD_REJECTED = frozenset({405, 501})
_TRANSIENT = frozenset({"rate_limited", "unavailable", "timeout"})
_FAILURES = frozenset({"denied", "rate_limited", "unavailable", "timeout", "absent", "needs_review"})

_LOGIN_SEGMENTS = frozenset({"login", "log-in", "signin", "sign-in", "sso", "auth"})
_LOGIN_TEXT = re.compile(r"\b(?:sign in|log in|login)\b", re.IGNORECASE)
_SOFT_404_TEXT = re.compile(
    r"\b(?:page not found|not found|404|no longer available|does not exist)\b", re.IGNORECASE)


class LinkResponseError(ValueError):
    """Invalid fixture input. Messages are fixed and never repeat the input."""


def _matches(pattern: re.Pattern[str], value: Any) -> bool:
    return type(value) is str and pattern.fullmatch(value) is not None


def _int_in(value: Any, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _check_time(value: Any) -> None:
    if not _matches(_TIME, value):
        raise LinkResponseError("checked_at: UTC timestamp at whole-second precision required")
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise LinkResponseError("checked_at: invalid calendar timestamp") from None


def _check_response(response: Any) -> dict[str, Any]:
    if type(response) is not dict or any(type(k) is not str for k in response):
        raise LinkResponseError("fixture response: object required")
    if not set(response) <= _RESPONSE_KEYS:
        raise LinkResponseError("fixture response: unsupported field")
    if "timeout" in response:
        if set(response) != {"timeout"} or response["timeout"] is not True:
            raise LinkResponseError("fixture response: a timeout carries no other fields")
        return {"timeout": True}
    if not _int_in(response.get("status"), 100, 599):
        raise LinkResponseError("fixture response: status 100-599 required")
    headers = response.get("headers", {})
    if (type(headers) is not dict or not set(headers) <= _HEADER_KEYS
            or any(type(k) is not str for k in headers)
            or any(type(v) is not str or len(v) > _MAX_LOCATION for v in headers.values())):
        raise LinkResponseError("fixture response: unsupported headers")
    if "body_bytes" in response and not _int_in(response["body_bytes"], 0, 1 << 40):
        raise LinkResponseError("fixture response: invalid body size")
    if "text" in response and (type(response["text"]) is not str or len(response["text"]) > _MAX_TEXT):
        raise LinkResponseError("fixture response: invalid text")
    if "sha256" in response and not _matches(_SHA256, response["sha256"]):
        raise LinkResponseError("fixture response: invalid digest")
    return copy.deepcopy(response)


class FixtureTransport:
    """Replays recorded fictional responses keyed by ``(method, url)``.

    It never opens a connection. Each key holds an ordered list of responses
    consumed one per call; running out is a fixture-authoring error.
    """

    __slots__ = ("_script", "_used", "calls")

    def __init__(self, script: Any) -> None:
        if type(script) is not dict or not 1 <= len(script) <= _MAX_SCRIPT_ENTRIES:
            raise LinkResponseError("fixture script: bounded object required")
        checked: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for key, responses in script.items():
            if (type(key) is not tuple or len(key) != 2 or type(key[0]) is not str
                    or key[0] not in _METHODS or not _matches(_TARGET, key[1])):
                raise LinkResponseError("fixture script: (HEAD|GET, fixture URL) key required")
            if type(responses) is not list or not 1 <= len(responses) <= _MAX_RESPONSES_PER_ENTRY:
                raise LinkResponseError("fixture script: bounded response list required")
            checked[key] = [_check_response(r) for r in responses]
        self._script = checked
        self._used: dict[tuple[str, str], int] = {}
        self.calls: list[tuple[str, str]] = []

    def respond(self, method: str, url: str) -> dict[str, Any]:
        key = (method, url)
        self.calls.append(key)
        responses = self._script.get(key)
        index = self._used.get(key, 0)
        if responses is None or index >= len(responses):
            raise LinkResponseError("fixture script: no recorded response for this probe")
        self._used[key] = index + 1
        return copy.deepcopy(responses[index])


def _check_config(config: Any) -> dict[str, Any]:
    if type(config) is not dict or any(type(k) is not str for k in config) or set(config) != _CONFIG_KEYS:
        raise LinkResponseError("config: every budget and policy field is required, and no others")
    for key, (low, high) in _LIMITS.items():
        if not _int_in(config[key], low, high):
            raise LinkResponseError("config: budget outside the allowed finite range")
    if type(config["allow_get_fallback"]) is not bool:
        raise LinkResponseError("config: allow_get_fallback must be a boolean")
    prefixes = config["allowed_destinations"]
    if (type(prefixes) is not list or len(prefixes) > _MAX_DESTINATIONS
            or not all(_matches(_PREFIX, p) for p in prefixes)):
        raise LinkResponseError("config: allowed_destinations must be fixture URL prefixes ending in /")
    return {**{k: config[k] for k in _LIMITS},
            "allow_get_fallback": config["allow_get_fallback"],
            "allowed_destinations": tuple(prefixes)}


def _sanitize_destination(location: str) -> tuple[str | None, bool]:
    """Return a credential- and query-free fixture URL, or None when not acceptable."""
    if len(location) > _MAX_LOCATION or any(ord(c) < 0x21 or ord(c) > 0x7E for c in location):
        return None, False
    if location.startswith("/") and not location.startswith("//"):
        location = "https://example.invalid" + location
    try:
        parts = urlsplit(location)
        port = parts.port
    except ValueError:
        return None, False
    if (parts.scheme != "https" or parts.netloc != "example.invalid" or parts.hostname != "example.invalid"
            or parts.username is not None or parts.password is not None or port is not None):
        return None, False
    if not _matches(_PATH, parts.path) or any(seg in (".", "..") for seg in parts.path.split("/")):
        return None, False
    return "https://example.invalid" + parts.path, bool(parts.query)


def _soft_signal(url: str, text: str) -> str | None:
    segments = {seg.lower() for seg in urlsplit(url).path.split("/") if seg}
    if segments & _LOGIN_SEGMENTS or (_LOGIN_TEXT.search(text) and "password" in text.lower()):
        return "login_page"
    if _SOFT_404_TEXT.search(text):
        return "soft_404"
    return None


def classify_link_response(*, observation_id: Any, checked_at: Any, url: Any, enrollment: Any,
                           config: Any, transport: Any, expected_sha256: Any = None,
                           previous_result: Any = None) -> dict[str, Any]:
    """Probe one fixture target through the injected transport and classify the result."""
    if not _matches(_ID, observation_id):
        raise LinkResponseError("observation_id: synthetic URN required")
    _check_time(checked_at)
    if not _matches(_TARGET, url):
        raise LinkResponseError("url: fixture URL without query, credentials or fragment required")
    budget = _check_config(config)
    if type(transport) is not FixtureTransport:
        raise LinkResponseError("transport: only the offline FixtureTransport is accepted")
    if expected_sha256 is not None and not _matches(_SHA256, expected_sha256):
        raise LinkResponseError("expected_sha256: lowercase hex digest or None required")
    if previous_result is not None and (type(previous_result) is not str or previous_result not in RESULTS):
        raise LinkResponseError("previous_result: known result class or None required")
    if type(enrollment) is not str:
        raise LinkResponseError("enrollment: string required")

    state: dict[str, Any] = {
        "http_status": None, "redirect_destination": None, "redirect_hops": 0,
        "query_redacted": False, "get_fallback_used": False, "attempts": [],
        "retries_used": 0, "retry_eligible": False, "retry_after_seconds": None,
        "change_review_required": False,
    }

    def finish(result: str, reason: str) -> dict[str, Any]:
        receipt = {
            "schema_version": SCHEMA_VERSION, "synthetic": True, "publication_eligible": False,
            "claim_confirmed": False, "observation_id": observation_id, "checked_at": checked_at,
            "url": url, "result": result, "reason": reason, **state,
            "recovered": previous_result in _FAILURES and result in ("reachable", "moved"),
        }
        return receipt

    if enrollment != _ENROLLED:
        return finish("policy_hold", "not_enrolled")

    method, current = "HEAD", url
    seen = {url}
    permanent = False
    max_calls = (budget["max_redirects"] + 1) * (budget["max_retries"] + 2) + 1
    while len(state["attempts"]) < max_calls:
        response = transport.respond(method, current)
        status = response.get("status")
        state["http_status"] = status
        state["retry_after_seconds"] = None

        def record(outcome: str) -> None:
            state["attempts"].append({"method": method, "status": status, "outcome": outcome})

        transient: str | None = None
        if response.get("timeout"):
            record("timeout")
            transient = "timeout"
        elif method == "HEAD" and status in _HEAD_REJECTED:
            record("head_rejected")
            if not budget["allow_get_fallback"]:
                return finish("policy_hold", "head_rejected_no_fallback")
            method = "GET"
            state["get_fallback_used"] = True
            continue
        elif status in _PERMANENT or status in _TEMPORARY:
            record("redirect")
            location = response.get("headers", {}).get("location")
            if location is None:
                return finish("needs_review", "redirect_without_location")
            destination, redacted = _sanitize_destination(location)
            if destination is None or not destination.startswith(budget["allowed_destinations"]):
                return finish("policy_hold", "disallowed_destination")
            if destination in seen:
                return finish("needs_review", "redirect_loop")
            if state["redirect_hops"] >= budget["max_redirects"]:
                return finish("needs_review", "redirect_budget_exceeded")
            state["redirect_hops"] += 1
            state["redirect_destination"] = destination
            state["query_redacted"] = state["query_redacted"] or redacted
            permanent = permanent or status in _PERMANENT
            seen.add(destination)
            current = destination
            continue
        elif 200 <= status <= 299:
            if response.get("body_bytes", 0) > budget["max_response_bytes"]:
                record("needs_review")
                return finish("needs_review", "response_too_large")
            signal = _soft_signal(current, response.get("text", ""))
            if signal is not None:
                record("needs_review")
                return finish("needs_review", signal)
            if expected_sha256 is not None and response.get("sha256") not in (None, expected_sha256):
                state["change_review_required"] = True
            result = "moved" if permanent else "reachable"
            record(result)
            return finish(result, "permanent_redirect" if permanent else "ok")
        elif status in (401, 403):
            record("denied")
            return finish("denied", "access_denied")
        elif status in (404, 410):
            record("absent")
            return finish("absent", "gone" if status == 410 else "not_found")
        elif status == 429:
            record("rate_limited")
            header = response.get("headers", {}).get("retry-after")
            wait = int(header) if _matches(_RETRY_AFTER, header) else None
            state["retry_after_seconds"] = wait
            if wait is not None and wait > budget["max_retry_after_seconds"]:
                state["retry_eligible"] = True
                return finish("rate_limited", "retry_after_exceeds_budget")
            transient = "rate_limited"
        elif 500 <= status <= 599:
            record("unavailable")
            transient = "unavailable"
        else:
            record("needs_review")
            return finish("needs_review", "unexpected_status")

        if state["retries_used"] >= budget["max_retries"]:
            state["retry_eligible"] = True
            return finish(transient, "retry_budget_exhausted")
        state["retries_used"] += 1
    raise LinkResponseError("probe bound exceeded")  # unreachable with validated budgets
