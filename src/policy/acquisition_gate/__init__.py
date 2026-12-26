"""CP-03.02 acquisition gate: rights before retrieval and retention (synthetic only).

The gate wraps an injected ``fetch`` function. It calls ``fetch`` only after:
1. the request has a clean shape and an https URL with no credentials or query,
2. the URL is inside the exact scope of a retention rule for that source
   (a path with a ``.`` or ``..`` segment or a backslash, also in
   percent-encoded form, is out of scope; the checked URL is the one passed
   to ``fetch``),
3. the injected ``decide`` callable allows the ``retrieve`` operation,
4. the rule's request limit has room.
Any other case is a denial and makes zero outbound calls. A ``decide`` error
is a denial.

If ``fetch`` raises, the result is a denial with the fixed code
``fetch_failed``. If the sink raises, the result is a denial with the fixed
code ``store_failed``, no evidence is returned and the gate tries to delete
the key. The exception text is never logged or returned. A failed attempt
still counts as an outbound call and uses its request-limit slot, because it
may have reached the source.

Stored evidence is accepted only if ``decide`` also allows ``store`` and the
rule gives a storage class, an access role and an expiry. Raw bytes go to an
injected sink, never to Git or to a log. The log keeps fixed codes, source id
and material id only. It never keeps bodies, headers, credentials, query strings
or URLs.

The rule's ``cache_allowed`` and ``attribution`` values are recorded with the
evidence and passed to the sink. The gate does not enforce them. A sink or a
later reader must not treat them as a grant. Enforcement belongs to CP-03.03.

``decide(request) -> object with .allowed`` fits the CP-03.01 evaluator through
``functools.partial(evaluate, registry)``. This module does not import it.
A synthetic rule never satisfies a production request. Nothing here retrieves
real data or proves a real right.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import secrets
from urllib.parse import unquote, urlsplit

DENIED, SENT = "denied", "sent"


def _time(value):
    if type(value) is not str or not value.endswith("Z"):
        raise ValueError("timestamp")
    return datetime.fromisoformat(value[:-1] + "+00:00").astimezone(timezone.utc)


@dataclass(frozen=True)
class Rule:
    """Per source and material: the exact collection and retention limits."""

    source_id: str
    material_id: str
    url_prefixes: tuple
    data_category: str
    max_requests: int
    window_seconds: int
    cache_allowed: bool
    attribution: str | None
    storage_class: str | None   # None means no storage is authorized
    access_role: str | None
    retention_seconds: int | None
    synthetic: bool = True


@dataclass(frozen=True)
class Outcome:
    status: str
    reasons: tuple = ()
    evidence: dict | None = None


def scrub_url(url):
    """Return scheme, host (plus explicit port if any) and path only. Never keep userinfo, query or fragment."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{parts.port}" if parts.port is not None else host
    return f"{parts.scheme}://{netloc}{parts.path}"


def _has_dot_segment(path):
    """True if the path has a backslash, or a ``.`` or ``..`` segment.

    The check runs again after each round of percent-decoding. Some servers
    treat a backslash as a path separator, so any backslash fails closed, and
    segments are split on both ``/`` and ``\\``.
    """
    for _ in range(8):
        if "\\" in path:
            return True
        if any(seg in (".", "..") for seg in path.replace("\\", "/").split("/")):
            return True
        decoded = unquote(path)
        if decoded == path:
            return False
        path = decoded
    return True  # still changing after many rounds: fail closed


class Gate:
    def __init__(self, rules, decide, fetch, sink, clock):
        self._rules = {(r.source_id, r.material_id): r for r in rules}
        self._max_window = {}
        for r in self._rules.values():
            prev = self._max_window.get(r.source_id)
            if prev is None or r.window_seconds > prev:
                self._max_window[r.source_id] = r.window_seconds
        self._decide = decide
        self._fetch = fetch
        self._sink = sink
        self._clock = clock
        self._sent = {}
        self._queue = []
        self.log = []
        self.outbound_calls = 0

    def _record(self, code, request):
        self.log.append({"code": code, "source_id": request.get("source_id"),
                         "material_id": request.get("material_id")})

    def _deny(self, request, *reasons):
        self._record("denied:" + reasons[0], request)
        return Outcome(DENIED, reasons)

    def _allowed(self, request, operation, rule):
        decision_request = {
            "product_id": request["product_id"], "operation": operation,
            "as_of": request["as_of"], "production": request["production"],
            "fields": [{"path": request["field_path"],
                        "sources": [{"source_id": rule.source_id, "material_id": rule.material_id}]}],
        }
        try:
            return self._decide(decision_request).allowed is True
        except Exception:
            return False

    def request(self, request):
        keys = {"source_id", "material_id", "product_id", "field_path", "url", "as_of",
                "production", "data_category", "credentialed", "store"}
        if type(request) is not dict or set(request) != keys:
            return self._deny({}, "request_shape_invalid")
        str_fields = ("source_id", "material_id", "product_id", "field_path", "url", "as_of", "data_category")
        try:
            strings_ok = all(type(request[k]) is str for k in str_fields)
            url_raw = request["url"] if strings_ok else ""
            no_space = strings_ok and not any(c.isspace() for c in url_raw)
            url = urlsplit(url_raw)
            _time(request["as_of"])
            valid = (strings_ok and no_space and url.scheme == "https" and bool(url.hostname)
                     and url.port is None and url.netloc == url.hostname
                     and url.username is None and url.password is None
                     and not url.query and not url.fragment
                     and type(request["production"]) is bool
                     and type(request["credentialed"]) is bool and type(request["store"]) is bool)
        except (ValueError, TypeError, AttributeError):
            valid = False
        if not valid:
            sid = request.get("source_id") if type(request.get("source_id")) is str else None
            return self._deny({"source_id": sid}, "request_shape_invalid")
        rule = self._rules.get((request["source_id"], request["material_id"]))
        if rule is None:
            return self._deny(request, "no_rule")
        if request["production"] and rule.synthetic:
            return self._deny(request, "synthetic_rule_in_production")
        clean = scrub_url(request["url"])
        if _has_dot_segment(urlsplit(clean).path):
            return self._deny(request, "url_out_of_scope")
        if not any(clean == p or clean.startswith(p if p.endswith("/") else p + "/")
                   for p in rule.url_prefixes):
            return self._deny(request, "url_out_of_scope")
        if request["data_category"] != rule.data_category:
            return self._deny(request, "data_category_mismatch")
        if request["credentialed"]:
            return self._deny(request, "credentialed_access_not_authorized")
        if not self._allowed(request, "retrieve", rule):
            return self._deny(request, "retrieve_not_permitted")
        if request["store"]:
            if (rule.storage_class is None or rule.access_role is None
                    or rule.retention_seconds is None or rule.retention_seconds <= 0):
                return self._deny(request, "retention_not_authorized")
            if not self._allowed(request, "store", rule):
                return self._deny(request, "store_not_permitted")
        now = self._clock()
        history = self._sent.get(rule.source_id, [])
        if sum(1 for t in history if now - t < rule.window_seconds) >= rule.max_requests:
            return self._deny(request, "request_limit_reached")
        max_window = max(self._max_window.get(rule.source_id, rule.window_seconds), rule.window_seconds)
        self._sent[rule.source_id] = [t for t in history if now - t < max_window] + [now]

        self.outbound_calls += 1
        self._record("sent", request)
        try:
            body = self._fetch(clean)
        except Exception:
            return self._deny(request, "fetch_failed")
        if type(body) is not bytes:
            return self._deny(request, "response_not_bytes")
        evidence = None
        if request["store"]:
            expires = datetime.fromtimestamp(now + rule.retention_seconds, timezone.utc)
            content_sha256 = hashlib.sha256(body).hexdigest()
            nonce = secrets.token_hex(16)
            key_material = (
                f"{rule.source_id}\x00{rule.material_id}\x00{content_sha256}\x00{self.outbound_calls}\x00{nonce}"
            ).encode("utf-8")
            evidence = {
                "key": hashlib.sha256(key_material).hexdigest(),
                "content_sha256": content_sha256,
                "source_id": rule.source_id, "material_id": rule.material_id,
                "storage_class": rule.storage_class, "access_role": rule.access_role,
                "expires_at": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "expires_epoch": now + rule.retention_seconds,
                "attribution": rule.attribution, "cache_allowed": rule.cache_allowed,
                "synthetic": rule.synthetic,
            }
            try:
                self._sink.put(evidence["key"], body, {k: v for k, v in evidence.items()})
            except Exception:
                try:
                    self._sink.delete(evidence["key"])
                except Exception:
                    pass
                return self._deny(request, "store_failed")
        return Outcome(SENT, (), evidence)

    def enqueue(self, request):
        """Queue a request. It is checked again when it runs."""
        self._queue.append(request)

    def cancel_source(self, source_id):
        """Drop queued work for a source whose decision changed. Returns the count."""
        kept = [r for r in self._queue if r.get("source_id") != source_id]
        count = len(self._queue) - len(kept)
        self._queue = kept
        for _ in range(count):
            self.log.append({"code": "cancelled", "source_id": source_id, "material_id": None})
        return count

    def run_queue(self):
        queue, self._queue = self._queue, []
        return [self.request(r) for r in queue]

    def purge_expired(self):
        """Delete stored evidence past its expiry. Returns the number deleted."""
        now = self._clock()
        return sum(1 for key, meta in list(self._sink.items())
                   if meta["expires_epoch"] <= now and self._sink.delete(key))
