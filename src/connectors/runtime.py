"""CP-04.01 connector runtime: discover, fetch, parse and emit (synthetic draft).

The runtime owns every boundary. An adapter only proposes start URLs, turns a
parsed page into candidate items and proposes the next page. The runtime:

* checks the destination against the manifest allowlist before every request;
* asks the injected rights check for a ``retrieve`` permit before every request,
  including redirects and later pages, and denies when no check is given;
* gives the transport only the credentials that the scope declares;
* enforces request, page, byte, redirect, item and observation limits;
* parses bytes with the bounded untrusted-JSON parser;
* emits only frozen ``CandidateObservation`` objects in state ``candidate``.

There is no publish, approve or review operation here. This module opens no
socket and performs no retrieval itself: the caller injects the transport. The
worker runtime (D-010) and first source (D-009) are still awaiting decision, so
only synthetic transports exist in this repository.

Failures carry fixed codes. They never echo source text or credential values.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
from itertools import islice
import json
import re
from types import MappingProxyType
from typing import Any, Callable, Iterable, Mapping, Optional, Protocol
from urllib.parse import unquote, unquote_plus, urlsplit

from src.connectors.manifest import load_manifest
from src.security.input_controls import (
    MAX_DECIMAL_DIGITS, MAX_DECIMAL_EXPONENT, MAX_INTEGER_DIGITS, UnsafeJSONError,
    parse_untrusted_json,
)

CANDIDATE_STATE = "candidate"
RETRIEVE = "retrieve"
MAX_VALUE_TEXT = 10_000
MAX_REJECTED_ITEMS = 100_000  # parser items a run may handle beyond its observation quota
_ITEM_KEYS = frozenset({"subject", "field_path", "value"})
_SUBJECT = re.compile(r"urn:pya:[a-z0-9][a-z0-9:._-]{0,199}")
# The reason codes and the decision id format of the CP-03.01 evaluator (PR #135).
_REASON = re.compile(r"(?:field\[[0-9]{1,6}\]:)?(?:" + "|".join((
    "basis_cannot_clear", "conditions_not_enforceable", "conflicting_decisions",
    "duplicate_field_path", "duplicate_source", "expired", "field_excluded",
    "input_not_plain_json", "no_active_decision", "no_decision", "no_fields_requested",
    "no_source_provenance", "not_yet_effective", "operation_conditional", "operation_deny",
    "operation_revoked", "operation_unknown", "production_not_supported",
    "registry_invalid", "request_shape_invalid", "request_text_invalid",
    "request_time_invalid", "source_excluded_built_in", "source_excluded_standing",
    "synthetic_decision_in_production", "synthetic_registry_in_production",
    "wrong_product")) + ")")
_DECISION_ID = re.compile(r"urn:pya:[a-z0-9][a-z0-9:._-]{1,191}")
_RUN_ID = re.compile(r"urn:pya:synthetic:run:[a-z0-9][a-z0-9:._-]{0,199}")
_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_PATH_CHARS = re.compile(r"(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/]|%[0-9A-Fa-f]{2})*")
_QUERY_CHARS = re.compile(r"(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/?]|%[0-9A-Fa-f]{2})*")
_UNSAFE_TEXT = re.compile(r"[\x00\ud800-\udfff]")  # NUL, or not encodable as UTF-8
_PLAIN_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")
REDACTED = "[redacted]"
_UNQUOTE_ROUNDS = 4  # bounded: deeper nesting is refused as a possible secret


class ConnectorConfigError(ValueError):
    """The run cannot start. Raised before any request. Fixed text only."""


@dataclass(frozen=True)
class ScopeView:
    """What an adapter may see about its scope: no credentials, product or rights."""

    scope_id: str
    source_id: str
    material_id: str
    field_paths: tuple


@dataclass(frozen=True)
class FetchRequest:
    """One request handed to the transport. The transport must not follow redirects."""

    url: str
    timeout_seconds: int
    max_response_bytes: int
    credentials: Mapping[str, str] = field(repr=False)


@dataclass(frozen=True)
class FetchResponse:
    status: int
    body: bytes = b""
    location: Optional[str] = None


class Adapter(Protocol):
    def discover(self, scope: ScopeView) -> Iterable[str]: ...

    def parse(self, page: Any, scope: ScopeView) -> Iterable[Mapping[str, Any]]: ...

    def next_page(self, page: Any, url: str, scope: ScopeView) -> Optional[str]: ...


Transport = Callable[[FetchRequest], FetchResponse]
# A rights check takes a CP-03.01-shaped request dict and returns an object with
# ``allowed`` (bool) and ``decision_refs`` (sequence). The draft evaluator in
# PR #135 (``src.policy.source_use.evaluate``) has this shape when bound to a
# registry; this module does not import it.
RightsCheck = Callable[[dict], Any]


@dataclass(frozen=True)
class RequestReceipt:
    receipt_id: str
    run_id: str
    sequence: int
    scope_id: str
    url: str
    requested_at: str
    outcome: str
    status: Optional[int]
    content_sha256: Optional[str]
    byte_length: int
    rights_decision_refs: tuple
    connector_id: str
    connector_version: str
    parser_version: str
    synthetic: bool = True

    def as_dict(self):
        result = {name: getattr(self, name) for name in self.__dataclass_fields__}
        result["rights_decision_refs"] = [list(ref) for ref in self.rights_decision_refs]
        return result


@dataclass(frozen=True)
class CandidateObservation:
    """An unreviewed observation. It is never an approved catalog record."""

    observation_id: str
    run_id: str
    scope_id: str
    source_id: str
    material_id: str
    subject: str
    field_path: str
    value: Any
    receipt_id: str
    content_sha256: str
    rights_decision_refs: tuple
    connector_id: str
    connector_version: str
    parser_version: str
    synthetic: bool = True

    @property
    def state(self):
        return CANDIDATE_STATE


@dataclass(frozen=True)
class Failure:
    code: str
    scope_id: Optional[str] = None
    index: Optional[int] = None
    reasons: tuple = ()


@dataclass(frozen=True)
class RunResult:
    run_id: str
    observations: tuple
    receipts: tuple
    failures: tuple
    synthetic: bool = True


class _Stop(Exception):
    """Internal: stop the current scope or run with one failure."""

    def __init__(self, failure, whole_run=False):
        super().__init__(failure.code)
        self.failure = failure
        self.whole_run = whole_run


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _digest(*parts):
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


class _Run:
    def __init__(self, manifest, adapter, transport, rights_check, credentials, clock, run_id):
        self.manifest = manifest
        self.adapter = adapter
        self.transport = transport
        self.rights_check = rights_check
        self.credentials = credentials
        self.clock = clock
        self.run_id = run_id
        self.quotas = manifest["quotas"]
        self.secrets = tuple(sorted({v for v in credentials.values() if v}, key=len, reverse=True))
        self.secret_numbers = {Decimal(v) for v in self.secrets if _PLAIN_NUMBER.fullmatch(v)}
        self.requests = 0
        self.items = 0
        self.observations = []
        self.receipts = []
        self.failures = []

    # -- helpers ---------------------------------------------------------
    def _now(self):
        try:
            value = self.clock()
        except Exception:
            value = None
        if type(value) is not str or _TIMESTAMP.fullmatch(value) is None:
            raise _Stop(Failure("clock_invalid"), whole_run=True)
        return value

    def _redact(self, text):
        for secret in self.secrets:
            text = text.replace(secret, REDACTED)
        if self._has_secret(text):
            return REDACTED  # an encoded secret cannot be cut out exactly
        return text

    def _has_secret(self, text):
        """True when text holds a secret, also in percent-encoded form.

        Decoding repeats a bounded number of rounds. Text that still decodes
        further after the last round counts as holding a secret (fail closed).
        """
        if not self.secrets:
            return False
        forms = frontier = {text}
        for _round in range(_UNQUOTE_ROUNDS):
            frontier = {decode(form) for form in frontier
                        for decode in (unquote, unquote_plus)} - forms
            if not frontier:
                break
            forms = forms | frontier
        else:
            if any(decode(form) != form for form in frontier
                   for decode in (unquote, unquote_plus)):
                return True
        return any(secret in form for form in forms for secret in self.secrets)

    def _value_has_secret(self, value):
        """The same check for text or an exact number. A number may also equal a secret."""
        if type(value) is str:
            return self._has_secret(value)
        number = Decimal(value)
        return self._has_secret(format(number, "f")) or number in self.secret_numbers

    def _match_destination(self, scope, url):
        """Return the allowlisted destination that matches url, or None."""
        if type(url) is not str or len(url) > 2048:
            return None
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            return None
        if (parts.scheme != "https" or parts.username is not None or parts.password is not None
                or port is not None or parts.fragment or parts.geturl() != url
                or "//" in parts.path
                or _PATH_CHARS.fullmatch(parts.path) is None
                or _QUERY_CHARS.fullmatch(parts.query) is None):
            return None
        decoded_segments = []
        for segment in parts.path.split("/"):
            decoded = unquote(segment)
            # Refuse ``;`` path parameters: some origins strip them before they
            # resolve the path, so ``public;x`` or ``..;`` (the Tomcat ``..;/``
            # class) would be matched here to another destination, with its
            # credentials, than the one the origin serves.
            if (decoded in (".", "..") or ";" in decoded
                    or "/" in decoded or "\\" in decoded):
                return None
            decoded_segments.append(decoded)
        decoded_path = "/".join(decoded_segments)
        host = parts.netloc
        best = None
        best_len = -1
        for dest in scope["destinations"]:
            norm = dest["path_prefix"].rstrip("/") or "/"
            matched = decoded_path.startswith("/") if norm == "/" else (
                decoded_path == norm or decoded_path.startswith(norm + "/")
            )
            if host == dest["host"] and matched:
                if len(norm) > best_len:
                    best = dest
                    best_len = len(norm)
        return best

    def _rights(self, scope, as_of):
        request = {
            "product_id": scope["product_id"],
            "operation": RETRIEVE,
            "as_of": as_of,
            "production": False,
            "fields": [
                {"path": path,
                 "sources": [{"source_id": scope["source_id"], "material_id": scope["material_id"]}]}
                for path in scope["field_paths"]
            ],
        }
        if self.rights_check is None:
            raise _Stop(Failure("rights_check_missing", scope["scope_id"]))
        try:
            verdict = self.rights_check(copy.deepcopy(request))
            allowed = getattr(verdict, "allowed", None)
            reasons = tuple(r for r in tuple(getattr(verdict, "reasons", ()) or ())
                            if type(r) is str and _REASON.fullmatch(r)
                            and not self._has_secret(r))
            refs = json.loads(json.dumps(list(getattr(verdict, "decision_refs", ()) or ()),
                                         allow_nan=False))
        except Exception:
            raise _Stop(Failure("rights_check_error", scope["scope_id"])) from None
        if allowed is not True:
            raise _Stop(Failure("rights_denied", scope["scope_id"], reasons=reasons))
        if not refs or not all(self._valid_ref(ref) for ref in refs):
            raise _Stop(Failure("rights_permit_without_decision_ref", scope["scope_id"]))
        return tuple(tuple(ref) for ref in refs)

    def _valid_ref(self, ref):
        """True for [decision id, revision] without a credential value in it."""
        return (type(ref) is list and len(ref) == 2
                and type(ref[0]) is str and _DECISION_ID.fullmatch(ref[0]) is not None
                and type(ref[1]) is int and ref[1] >= 1
                and not any(self._value_has_secret(part) for part in ref))

    def _receipt(self, scope, url, requested_at, outcome, status, body, refs):
        sequence = len(self.receipts)
        # A body over the byte limit is not hashed: only its length is recorded.
        hashed = body is not None and len(body) <= self.quotas["max_response_bytes"]
        receipt = RequestReceipt(
            receipt_id="urn:pya:synthetic:receipt:" + _digest(self.run_id, str(sequence)),
            run_id=self.run_id, sequence=sequence, scope_id=scope["scope_id"],
            url=self._redact(url), requested_at=requested_at, outcome=outcome, status=status,
            content_sha256=hashlib.sha256(body).hexdigest() if hashed else None,
            byte_length=len(body) if body is not None else 0, rights_decision_refs=refs,
            connector_id=self.manifest["connector_id"],
            connector_version=self.manifest["connector_version"],
            parser_version=self.manifest["parser_version"])
        self.receipts.append(receipt)
        return receipt

    # -- stages ----------------------------------------------------------
    def fetch(self, scope, url, completed):
        """Fetch one page, following redirects only inside the allowlist.

        Return its receipt, body and final URL. A URL in completed, also as a
        redirect target, is not requested again.
        """
        sid = scope["scope_id"]
        for _hop in range(self.quotas["max_redirects"] + 1):
            dest = self._match_destination(scope, url)
            if dest is None:
                raise _Stop(Failure("destination_not_allowlisted", sid))
            if url in completed:
                raise _Stop(Failure("pagination_loop", sid))
            # Only the credentials the manifest ties to this destination, per hop.
            allowed_creds = MappingProxyType(
                {key: self.credentials[key] for key in dest.get("credential_ids", ())
                 if key in scope["credential_ids"]})
            if self._has_secret(url):
                raise _Stop(Failure("credential_in_url", sid))
            if self.requests >= self.quotas["max_requests_per_run"]:
                raise _Stop(Failure("request_quota_exceeded", sid), whole_run=True)
            requested_at = self._now()
            refs = self._rights(scope, requested_at)
            self.requests += 1
            request = FetchRequest(url, self.quotas["timeout_seconds"],
                                   self.quotas["max_response_bytes"], allowed_creds)
            try:
                response = self.transport(request)
            except Exception:
                self._receipt(scope, url, requested_at, "transport_error", None, None, refs)
                raise _Stop(Failure("transport_error", sid)) from None
            if (type(response) is not FetchResponse or type(response.status) is not int
                    or type(response.body) is not bytes):
                self._receipt(scope, url, requested_at, "transport_error", None, None, refs)
                raise _Stop(Failure("transport_response_invalid", sid))
            if len(response.body) > self.quotas["max_response_bytes"]:
                self._receipt(scope, url, requested_at, "too_large", response.status,
                              response.body, refs)
                raise _Stop(Failure("response_too_large", sid))
            if response.status in (301, 302, 303, 307, 308):
                self._receipt(scope, url, requested_at, "redirect", response.status,
                              response.body, refs)
                url = response.location
                continue
            if response.status != 200:
                self._receipt(scope, url, requested_at, "http_error", response.status,
                              response.body, refs)
                raise _Stop(Failure("http_status_not_ok", sid))
            receipt = self._receipt(scope, url, requested_at, "fetched", 200, response.body, refs)
            return receipt, response.body, url
        raise _Stop(Failure("too_many_redirects", sid))

    def parse(self, scope, view, receipt, body):
        sid = scope["scope_id"]
        try:
            page = parse_untrusted_json(body, max_bytes=self.quotas["max_response_bytes"])
        except UnsafeJSONError:
            raise _Stop(Failure("malformed_content", sid)) from None
        # Rejected items count too: each one leaves a failure behind.
        limit = self.quotas["max_observations_per_run"] + MAX_REJECTED_ITEMS
        try:
            items = list(islice(self.adapter.parse(copy.deepcopy(page), view),
                                limit - self.items + 1))
        except Exception:
            raise _Stop(Failure("adapter_parse_error", sid)) from None
        for index, item in enumerate(items):
            self.items += 1
            if self.items > limit:
                raise _Stop(Failure("item_limit_exceeded", sid), whole_run=True)
            self.emit(scope, receipt, index, item)
        return page

    def _valid_value(self, value):
        """Hold adapter output to the limits the bounded parser sets for source data."""
        if type(value) is bool:
            return True
        if type(value) is int:
            return abs(value) < 10 ** MAX_INTEGER_DIGITS
        if type(value) is Decimal and value.is_finite():
            _sign, digits, exponent = value.as_tuple()
            return len(digits) <= MAX_DECIMAL_DIGITS and abs(exponent) <= MAX_DECIMAL_EXPONENT
        if type(value) is str:
            return 0 < len(value) <= MAX_VALUE_TEXT and _UNSAFE_TEXT.search(value) is None
        return False

    def _read_item(self, item):
        """Return (subject, field path, value), or None for any other shape.

        The mapping can be adapter code, so reading it may raise or never end.
        """
        try:
            if (isinstance(item, Mapping)
                    and set(islice(item.keys(), len(_ITEM_KEYS) + 1)) == _ITEM_KEYS):
                return item["subject"], item["field_path"], item["value"]
        except Exception:
            pass
        return None

    def emit(self, scope, receipt, index, item):
        sid = scope["scope_id"]
        fields = self._read_item(item)
        if fields is None:
            self.failures.append(Failure("observation_shape_invalid", sid, index))
            return
        subject, path, value = fields
        if type(subject) is not str or _SUBJECT.fullmatch(subject) is None:
            self.failures.append(Failure("observation_subject_invalid", sid, index))
            return
        if type(path) is not str or path not in scope["field_paths"]:
            self.failures.append(Failure("observation_field_not_in_scope", sid, index))
            return
        if not self._valid_value(value):
            self.failures.append(Failure("observation_value_invalid", sid, index))
            return
        if self._has_secret(subject) or self._value_has_secret(value):
            self.failures.append(Failure("observation_contains_credential", sid, index))
            return
        if len(self.observations) >= self.quotas["max_observations_per_run"]:
            raise _Stop(Failure("observation_quota_exceeded", sid), whole_run=True)
        self.observations.append(CandidateObservation(
            observation_id="urn:pya:synthetic:observation:" + _digest(
                self.run_id, receipt.receipt_id, str(index)),
            run_id=self.run_id, scope_id=sid, source_id=scope["source_id"],
            material_id=scope["material_id"], subject=subject, field_path=path, value=value,
            receipt_id=receipt.receipt_id, content_sha256=receipt.content_sha256,
            rights_decision_refs=receipt.rights_decision_refs,
            connector_id=self.manifest["connector_id"],
            connector_version=self.manifest["connector_version"],
            parser_version=self.manifest["parser_version"]))

    def run_scope(self, scope):
        sid = scope["scope_id"]
        view = ScopeView(sid, scope["source_id"], scope["material_id"], tuple(scope["field_paths"]))
        try:
            # One URL over the page quota is enough to trip it below.
            starts = list(islice(self.adapter.discover(view),
                                 self.quotas["max_pages_per_scope"] + 1))
        except Exception:
            raise _Stop(Failure("adapter_discover_error", sid)) from None
        if not starts:
            raise _Stop(Failure("nothing_discovered", sid))
        if any(type(url) is not str for url in starts):
            raise _Stop(Failure("destination_not_allowlisted", sid))
        paginate = "paginate" in self.manifest["capabilities"]
        pages = 0
        completed = set()  # requested and final URL of each fetched page
        for url in starts:
            while url is not None:
                if pages >= self.quotas["max_pages_per_scope"]:
                    raise _Stop(Failure("page_quota_exceeded", sid))
                if type(url) is not str:
                    raise _Stop(Failure("destination_not_allowlisted", sid))
                pages += 1
                receipt, body, final_url = self.fetch(scope, url, completed)
                completed.update((url, final_url))
                page = self.parse(scope, view, receipt, body)
                if not paginate:
                    break
                try:
                    url = self.adapter.next_page(copy.deepcopy(page), final_url, view)
                except Exception:
                    raise _Stop(Failure("adapter_next_page_error", sid)) from None

    def run(self):
        for scope in self.manifest["scopes"]:
            try:
                self.run_scope(scope)
            except _Stop as stop:
                self.failures.append(stop.failure)
                if stop.whole_run:
                    break
        return RunResult(self.run_id, tuple(self.observations), tuple(self.receipts),
                         tuple(self.failures))


def run_connector(manifest, adapter, *, transport, rights_check, run_id,
                  credentials=None, clock=_utc_now):
    """Run one synthetic connector pass and return candidates, receipts and failures.

    ``rights_check`` is required in the signature on purpose: pass ``None`` and
    every scope is denied with ``rights_check_missing``. ``credentials`` maps a
    declared credential id to its value; values never appear in results.
    """
    manifest = load_manifest(manifest)
    if type(run_id) is not str or _RUN_ID.fullmatch(run_id) is None:
        raise ConnectorConfigError("run_id must be a synthetic run URN")
    if not callable(transport):
        raise ConnectorConfigError("transport must be callable")
    if rights_check is not None and not callable(rights_check):
        raise ConnectorConfigError("rights_check must be callable or None")
    credentials = dict(credentials or {})
    declared = {entry["credential_id"] for entry in manifest["credentials"]}
    if set(credentials) != declared:
        raise ConnectorConfigError("credentials must match the declared credential ids exactly")
    if any(type(value) is not str or not value for value in credentials.values()):
        raise ConnectorConfigError("credential values must be non-empty text")
    return _Run(manifest, adapter, transport, rights_check, credentials, clock, run_id).run()
