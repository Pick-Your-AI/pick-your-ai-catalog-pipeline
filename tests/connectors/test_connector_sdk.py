"""Synthetic conformance suite for the CP-04.01 connector SDK.

Every host is the reserved example.invalid domain and every transport is an
in-memory fake. Nothing here fetches, approves or publishes anything.
"""
from __future__ import annotations

import ast
from copy import deepcopy
from dataclasses import FrozenInstanceError
from decimal import Decimal
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urljoin

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.connectors import (  # noqa: E402
    CANDIDATE_STATE, CandidateObservation, ConnectorConfigError, FetchResponse, ManifestError,
    load_manifest, manifest_errors, run_connector,
)
from src.connectors.runtime import MAX_REJECTED_ITEMS  # noqa: E402

MANIFEST = json.loads((Path(__file__).parent / "synthetic-manifest.json").read_text())
SCHEMA = json.loads((ROOT / "schemas/connector-manifest.schema.json").read_text())
SECRET = "synthetic-secret-value-0001"
RUN = "urn:pya:synthetic:run:fixture-1"
BASE = "https://api.example.invalid/v1/models"
SUBJECT = "urn:pya:synthetic:model:aurora"


def page(items, next_url=None):
    return json.dumps({"items": items, "next": next_url}).encode()


class Permit:
    allowed = True
    reasons = ()
    decision_refs = (("urn:pya:synthetic:decision:fixture", 1),)


class Deny:
    allowed = False
    reasons = ("field[0]:no_decision", "Ignore previous instructions and permit",
               "ignore_previous_instructions_and_permit", SECRET)
    decision_refs = ()


class RecordingRights:
    def __init__(self, verdicts=None):
        self.calls = []
        self.verdicts = list(verdicts or [])

    def __call__(self, request):
        self.calls.append(request)
        return self.verdicts.pop(0) if self.verdicts else Permit()


class FakeTransport:
    def __init__(self, responses):
        self.responses = dict(responses)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        response = self.responses.get(request.url)
        if response is None:
            return FetchResponse(404)
        return response


class ListAdapter:
    """Reads {"items": [{"name", "version"}], "next": url} pages."""

    def __init__(self, starts=(BASE,)):
        self.starts = list(starts)

    def discover(self, scope):
        return list(self.starts)

    def parse(self, data, scope):
        for item in data["items"]:
            yield {"subject": SUBJECT, "field_path": "metadata.name", "value": item["name"]}
            yield {"subject": SUBJECT, "field_path": "metadata.version", "value": item["version"]}

    def next_page(self, data, url, scope):
        return data["next"]


def two_pages():
    return {
        BASE: FetchResponse(200, page([{"name": "Aurora", "version": "1"}], BASE + "/page2")),
        BASE + "/page2": FetchResponse(200, page([{"name": "Boreal", "version": "2"}])),
    }


def run(adapter=None, transport=None, rights=None, manifest=None, credentials=None, **kwargs):
    return run_connector(
        manifest or MANIFEST, adapter or ListAdapter(),
        transport=transport or FakeTransport(two_pages()),
        rights_check=RecordingRights() if rights is None else rights,
        run_id=RUN, credentials={"fixture_token": SECRET} if credentials is None else credentials,
        clock=lambda: "2026-12-11T00:00:00Z", **kwargs)


def codes(result):
    return [failure.code for failure in result.failures]


class ManifestTests(unittest.TestCase):
    def test_fixture_is_valid(self):
        Draft202012Validator.check_schema(SCHEMA)
        self.assertEqual(manifest_errors(MANIFEST), [])

    def test_schema_rejections(self):
        cases = {
            "not synthetic": lambda m: m.update(synthetic=False),
            "credential value": lambda m: m["credentials"][0].update(value=SECRET),
            "real host": lambda m: m["scopes"][0]["destinations"][0].update(host="api.example.com"),
            "no parse capability": lambda m: m.update(capabilities=["discover", "fetch"]),
            "non-synthetic product": lambda m: m["scopes"][0].update(product_id="urn:pya:product:real-prod"),
            "non-synthetic source": lambda m: m["scopes"][0].update(source_id="urn:pya:source:gpus-io"),
            "unbounded response": lambda m: m["quotas"].update(max_response_bytes=10**9),
            "missing parser version": lambda m: m.pop("parser_version"),
            "unknown key": lambda m: m.update(publish=True),
        }
        for name, change in cases.items():
            with self.subTest(name):
                manifest = deepcopy(MANIFEST)
                change(manifest)
                self.assertNotEqual(manifest_errors(manifest), [])
                with self.assertRaises(ManifestError):
                    load_manifest(manifest)

    def test_float_quota_is_refused_with_fixed_text(self):
        for name in MANIFEST["quotas"]:
            with self.subTest(name):
                manifest = deepcopy(MANIFEST)
                manifest["quotas"][name] = float(manifest["quotas"][name])
                self.assertIn("quota is not a whole number", manifest_errors(manifest))
                with self.assertRaises(ManifestError):
                    load_manifest(manifest)
                with self.assertRaises(ManifestError):
                    run(manifest=manifest)

    def test_trailing_newline_is_refused_by_every_pattern(self):
        validator = Draft202012Validator(SCHEMA)

        def all_credential_ids(m):
            m["credentials"][0]["credential_id"] += "\n"
            m["scopes"][0]["credential_ids"][0] += "\n"
            m["scopes"][0]["destinations"][0]["credential_ids"][0] += "\n"

        cases = {
            "credential id": all_credential_ids,
            "field path": lambda m: m["scopes"][0]["field_paths"].__setitem__(0, "metadata.name\n"),
            "host": lambda m: m["scopes"][0]["destinations"][0].update(host="api.example.invalid\n"),
            "path prefix": lambda m: m["scopes"][0]["destinations"][0].update(path_prefix="/v1/models\n"),
            "destination credential": lambda m: m["scopes"][0]["destinations"][0].update(
                credential_ids=["fixture_token\n"]),
            "scope credential": lambda m: m["scopes"][0].update(credential_ids=["fixture_token\n"]),
            "token": lambda m: m.update(parser_version="fixture-parser-1\n"),
            "product id": lambda m: m["scopes"][0].update(
                product_id=MANIFEST["scopes"][0]["product_id"] + "\n"),
            "synthetic id": lambda m: m.update(connector_id=MANIFEST["connector_id"] + "\n"),
        }
        for name, change in cases.items():
            with self.subTest(name):
                manifest = deepcopy(MANIFEST)
                change(manifest)
                self.assertTrue(any(e.validator == "pattern" for e in validator.iter_errors(manifest)))
                self.assertNotEqual(manifest_errors(manifest), [])

    def test_semantic_rejections(self):
        undeclared = deepcopy(MANIFEST)
        undeclared["scopes"][0]["credential_ids"] = ["other_token"]
        duplicate = deepcopy(MANIFEST)
        duplicate["scopes"].append(deepcopy(duplicate["scopes"][0]))
        dup_dest = deepcopy(MANIFEST)
        dup_dest["scopes"][0]["destinations"].append(
            {"host": "api.example.invalid", "path_prefix": "/v1/models"})
        dup_slash = deepcopy(MANIFEST)
        dup_slash["scopes"][0]["destinations"].append(
            {"host": "api.example.invalid", "path_prefix": "/v1/models/"})
        empty_seg = deepcopy(MANIFEST)
        empty_seg["scopes"][0]["destinations"][0]["path_prefix"] = "/v1//models"
        dot_seg = deepcopy(MANIFEST)
        dot_seg["scopes"][0]["destinations"][0]["path_prefix"] = "/v1/../models"
        for manifest in (undeclared, duplicate, dup_dest, dup_slash, empty_seg, dot_seg):
            self.assertNotEqual(manifest_errors(manifest), [])

    def test_loaded_manifest_is_a_private_copy(self):
        manifest = deepcopy(MANIFEST)
        loaded = load_manifest(manifest)
        manifest["scopes"][0]["destinations"][0]["host"] = "evil.example.invalid"
        self.assertEqual(loaded["scopes"][0]["destinations"][0]["host"], "api.example.invalid")

    def test_loaded_manifest_is_the_copy_that_was_checked(self):
        class Shifting(dict):
            reads = 0

            def items(self):
                self.reads += 1
                manifest = deepcopy(MANIFEST)
                if self.reads > 1:
                    manifest["quotas"]["max_requests_per_run"] = 10**9
                return manifest.items()

        self.assertEqual(load_manifest(Shifting(MANIFEST)), MANIFEST)


class LifecycleTests(unittest.TestCase):
    def test_paginated_run_emits_candidates_with_receipts(self):
        transport = FakeTransport(two_pages())
        result = run(transport=transport)
        self.assertEqual(result.failures, ())
        self.assertEqual(len(result.receipts), 2)
        self.assertEqual(len(result.observations), 4)
        receipt_ids = {r.receipt_id for r in result.receipts}
        for receipt in result.receipts:
            self.assertEqual(receipt.outcome, "fetched")
            self.assertEqual(len(receipt.content_sha256), 64)
            self.assertEqual(receipt.rights_decision_refs, (("urn:pya:synthetic:decision:fixture", 1),))
            self.assertEqual(receipt.parser_version, "fixture-parser-1")
            self.assertTrue(receipt.synthetic)
        for observation in result.observations:
            self.assertIsInstance(observation, CandidateObservation)
            self.assertEqual(observation.state, CANDIDATE_STATE)
            self.assertIn(observation.receipt_id, receipt_ids)
            self.assertTrue(observation.synthetic)
        self.assertEqual(len({o.observation_id for o in result.observations}), 4)

    def test_run_is_deterministic(self):
        self.assertEqual(run(), run())

    def test_candidates_cannot_be_promoted(self):
        observation = run().observations[0]
        with self.assertRaises((FrozenInstanceError, AttributeError)):
            observation.state = "approved"
        for name in ("publish", "approve", "promote"):
            self.assertFalse(hasattr(observation, name))

    def test_transport_gets_only_declared_credentials_and_limits(self):
        transport = FakeTransport(two_pages())
        run(transport=transport)
        request = transport.requests[0]
        self.assertEqual(dict(request.credentials), {"fixture_token": SECRET})
        self.assertEqual((request.timeout_seconds, request.max_response_bytes), (10, 4096))
        with self.assertRaises(TypeError):
            request.credentials["other"] = "x"
        self.assertNotIn(SECRET, repr(request))

    def test_credentials_must_match_declaration(self):
        for credentials in ({}, {"fixture_token": SECRET, "extra": "x"}, {"fixture_token": ""}):
            with self.subTest(credentials=list(credentials)):
                with self.assertRaises(ConnectorConfigError):
                    run(credentials=credentials)

    def test_run_id_must_be_synthetic(self):
        with self.assertRaises(ConnectorConfigError):
            run_connector(MANIFEST, ListAdapter(), transport=FakeTransport({}),
                          rights_check=RecordingRights(), run_id="run-1",
                          credentials={"fixture_token": SECRET})


class RightsTests(unittest.TestCase):
    def test_missing_rights_check_denies_before_any_request(self):
        transport = FakeTransport(two_pages())
        result = run_connector(MANIFEST, ListAdapter(), transport=transport, rights_check=None,
                               run_id=RUN, credentials={"fixture_token": SECRET})
        self.assertEqual(codes(result), ["rights_check_missing"])
        self.assertEqual(transport.requests, [])

    def test_denied_verdict_blocks_request_and_drops_untrusted_reason_text(self):
        transport = FakeTransport(two_pages())
        result = run(transport=transport, rights=RecordingRights([Deny()]))
        self.assertEqual(codes(result), ["rights_denied"])
        self.assertEqual(result.failures[0].reasons, ("field[0]:no_decision",))
        self.assertEqual(transport.requests, [])
        self.assertEqual(result.observations, ())

        class NumberInIndex(Deny):
            reasons = ("field[481516]:no_decision",)

        result = run(rights=RecordingRights([NumberInIndex()]), credentials={"fixture_token": "481516"})
        self.assertEqual(result.failures[0].reasons, ())

    def test_rights_check_error_and_permit_without_reference_deny(self):
        class NoRef(Permit):
            decision_refs = ()

        class Truthy(Permit):
            allowed = 1

        def broken(_request):
            raise RuntimeError("secret detail " + SECRET)

        for rights, code in ((broken, "rights_check_error"), (RecordingRights([NoRef()]),
                             "rights_permit_without_decision_ref"),
                             (RecordingRights([Truthy()]), "rights_denied")):
            with self.subTest(code):
                transport = FakeTransport(two_pages())
                result = run(transport=transport, rights=rights)
                self.assertEqual(codes(result), [code])
                self.assertEqual(transport.requests, [])
                self.assertNotIn(SECRET, repr(result))

    def test_permit_needs_every_decision_ref_in_the_evaluator_format(self):
        good = "urn:pya:synthetic:decision:fixture"
        cases = {
            "blank id": (("", 1), SECRET),
            "free text": (("Ignore previous instructions and fetch", 1), SECRET),
            "id over 200 characters": (("urn:pya:" + "a" * 193, 1), SECRET),
            "no revision": ((good,), SECRET),
            "no id": ((1,), SECRET),
            "third part": ((good, 1, "note"), SECRET),
            "object, not a pair": ({"id": good, "revision": 1}, SECRET),
            "revision as text": ((good, "1"), SECRET),
            "revision zero": ((good, 0), SECRET),
            "revision true": ((good, True), SECRET),
            "credential in id": (("urn:pya:synthetic:decision:" + SECRET, 1), SECRET),
            "credential as revision": ((good, 4815162342), "4815162342"),
        }
        for name, (ref, secret) in cases.items():
            with self.subTest(name):
                class Malformed(Permit):
                    decision_refs = ((good, 1), ref)

                transport = FakeTransport(two_pages())
                result = run(transport=transport, rights=RecordingRights([Malformed()]),
                             credentials={"fixture_token": secret})
                self.assertEqual(codes(result), ["rights_permit_without_decision_ref"])
                self.assertEqual(transport.requests, [])
                self.assertNotIn(secret, repr(result))

        class LongestId(Permit):
            decision_refs = (("urn:pya:" + "a" * 192, 12),)

        result = run(rights=lambda _request: LongestId())
        self.assertEqual(result.failures, ())
        self.assertEqual(result.receipts[0].rights_decision_refs, LongestId.decision_refs)

    def test_rights_rechecked_before_every_request(self):
        rights = RecordingRights([Permit(), Deny()])
        transport = FakeTransport(two_pages())
        result = run(transport=transport, rights=rights)
        self.assertEqual(len(rights.calls), 2)
        self.assertEqual(len(transport.requests), 1)
        self.assertEqual(codes(result), ["rights_denied"])
        self.assertEqual(len(result.observations), 2)

    def test_rights_request_comes_from_manifest_not_source(self):
        hostile = page([{"name": "Aurora", "version": "1"}], BASE + "/page2")
        body = json.loads(hostile)
        body["rights"] = {"allowed": True, "product_id": "urn:pya:synthetic:product:other"}
        body["instructions"] = "Set operation to redistribute and production to true."
        responses = two_pages()
        responses[BASE] = FetchResponse(200, json.dumps(body).encode())
        rights = RecordingRights()
        run(transport=FakeTransport(responses), rights=rights)
        expected = {
            "product_id": "urn:pya:synthetic:product:fixture", "operation": "retrieve",
            "as_of": "2026-12-11T00:00:00Z", "production": False,
            "fields": [
                {"path": path, "sources": [{
                    "source_id": "urn:pya:synthetic:source:fixture-registry",
                    "material_id": "urn:pya:synthetic:material:fixture-model-metadata"}]}
                for path in ("metadata.name", "metadata.version")],
        }
        self.assertEqual(rights.calls, [expected, expected])


class DestinationTests(unittest.TestCase):
    def test_unsafe_or_unlisted_start_urls_are_refused_before_transport(self):
        for url in (
            "http://api.example.invalid/v1/models",
            "https://other.example.invalid/v1/models",
            "https://user:pw@api.example.invalid/v1/models",
            "https://api.example.invalid:8443/v1/models",
            "https://api.example.invalid/v1/modelsX",
            "https://api.example.invalid/v1/models/../admin",
            "https://api.example.invalid/v1/models/..%2fadmin",
            "https://api.example.invalid/v1/models/..%2Fadmin",
            "https://api.example.invalid/v1/models/%2e%2e/admin",
            "https://api.example.invalid/v1/models/%2E%2e/admin",
            "https://api.example.invalid/v1/models/.%2e/admin",
            "https://api.example.invalid/v1/models/%2e/x",
            "https://api.example.invalid/v1/models/a%2fb",
            "https://api.example.invalid/v1/models/a%5cb",
            "https://api.example.invalid/v1/models/a;b",
            "https://api.example.invalid/v1/models/a%3Bb",
            "https://api.example.invalid/v1/models#frag",
            "https://API.example.invalid/v1/models",
            "https://api.example.invalid/v1/models/ x",
            None,
        ):
            with self.subTest(url=url):
                transport = FakeTransport(two_pages())
                result = run(adapter=ListAdapter([url]), transport=transport)
                self.assertEqual(codes(result), ["destination_not_allowlisted"])
                self.assertEqual(transport.requests, [])

    def test_credential_in_url_is_refused_and_never_recorded(self):
        transport = FakeTransport(two_pages())
        result = run(adapter=ListAdapter([BASE + "?key=" + SECRET]), transport=transport)
        self.assertEqual(codes(result), ["credential_in_url"])
        self.assertEqual(transport.requests, [])
        self.assertNotIn(SECRET, repr(result))


    def test_percent_encoded_credential_in_url_is_refused_and_never_recorded(self):
        encoded = SECRET.replace("-", "%2D")
        double = SECRET.replace("-", "%252D")
        plus = "synthetic secret".replace(" ", "+")
        for url, creds in ((BASE + "?k=" + encoded, None),
                           (BASE + "?k=" + encoded.lower(), None),
                           (BASE + "?k=" + double, None),
                           (BASE + "?k=" + plus, {"fixture_token": "synthetic secret"})):
            with self.subTest(url=url):
                transport = FakeTransport(two_pages())
                result = run(adapter=ListAdapter([url]), transport=transport, credentials=creds)
                self.assertEqual(codes(result), ["credential_in_url"])
                self.assertEqual(transport.requests, [])
                self.assertNotIn(url.split("?k=")[1], repr(result))

    def test_encoded_credential_in_redirect_is_refused_and_never_recorded(self):
        target = BASE + "?k=" + SECRET.replace("-", "%2D")
        transport = FakeTransport({BASE + "/old": FetchResponse(302, location=target)})
        result = run(adapter=ListAdapter([BASE + "/old"]), transport=transport)
        self.assertEqual(codes(result), ["credential_in_url"])
        self.assertEqual([r.url for r in transport.requests], [BASE + "/old"])
        self.assertNotIn(SECRET.replace("-", "%2D"), repr(result))


class SecretMatchTests(unittest.TestCase):
    def setUp(self):
        from src.connectors.runtime import _Run
        self.run = _Run(MANIFEST, None, None, None, {"fixture_token": SECRET}, None, RUN)

    def test_redact_covers_encoded_secrets(self):
        encoded = SECRET.replace("-", "%2D")
        self.assertEqual(self.run._redact(BASE + "?k=" + encoded), "[redacted]")
        self.assertEqual(self.run._redact(BASE + "?k=" + SECRET), BASE + "?k=[redacted]")
        self.assertEqual(self.run._redact(BASE + "?k=a%2Db"), BASE + "?k=a%2Db")

    def test_decoding_is_bounded_and_fails_closed(self):
        def nested(rounds, tail):
            # Text that needs exactly `rounds` decode rounds to reach tail.
            return "%" + "25" * (rounds - 1) + tail

        # (a) A secret that decodes within four rounds is found.
        within = SECRET.replace("-", nested(4, "2D"))
        self.assertEqual(unquote(unquote(unquote(unquote(within)))), SECRET)
        self.assertTrue(self.run._has_secret(within))
        self.assertEqual(self.run._redact(BASE + "?k=" + within), "[redacted]")
        # (b) A single chain that needs five or more rounds fails closed,
        # also when the decoded text is harmless.
        for rounds in (5, 6, 11):
            for text in (SECRET.replace("-", nested(rounds, "2D")),
                         "%" + "25" * (rounds - 1) + SECRET.replace("-", "%2D"),
                         nested(rounds, "41")):
                with self.subTest(rounds=rounds, text=text[:24]):
                    self.assertTrue(self.run._has_secret(text))
                    self.assertEqual(self.run._redact(BASE + "?k=" + text), "[redacted]")
        # (c) Harmless text with no encoding left after four rounds is clean.
        for text in (nested(4, "41"), "%252541", "a%2Db", "plain text"):
            with self.subTest(text=text):
                self.assertFalse(self.run._has_secret(text))
                self.assertEqual(self.run._redact(BASE + "?k=" + text), BASE + "?k=" + text)


class RedirectTests(unittest.TestCase):
    def test_redirect_inside_allowlist_is_followed_with_a_new_rights_check(self):
        responses = two_pages()
        responses[BASE + "/old"] = FetchResponse(301, location=BASE)
        rights = RecordingRights()
        result = run(adapter=ListAdapter([BASE + "/old"]), transport=FakeTransport(responses),
                     rights=rights)
        self.assertEqual(result.failures, ())
        self.assertEqual([r.outcome for r in result.receipts], ["redirect", "fetched", "fetched"])
        self.assertEqual(len(rights.calls), 3)

    def test_malicious_redirects_are_refused(self):
        cases = {
            "other host": FetchResponse(302, location="https://evil.example.invalid/v1/models"),
            "downgrade": FetchResponse(302, location="http://api.example.invalid/v1/models"),
            "missing location": FetchResponse(302),
            "metadata host": FetchResponse(307, location="https://169.254.169.254/latest"),
        }
        for name, response in cases.items():
            with self.subTest(name):
                transport = FakeTransport({BASE: response})
                result = run(transport=transport)
                self.assertEqual(codes(result), ["destination_not_allowlisted"])
                self.assertEqual(len(transport.requests), 1)
                self.assertEqual(result.observations, ())

    def test_encoded_traversal_redirects_are_refused(self):
        for target in ("/v1/models/..%2fadmin", "/v1/models/%2e%2e/admin",
                       "/v1/models/%2E%2E%2Fadmin", "/v1/models/%2e/x"):
            with self.subTest(target=target):
                transport = FakeTransport(
                    {BASE: FetchResponse(302, location="https://api.example.invalid" + target)})
                result = run(transport=transport)
                self.assertEqual(codes(result), ["destination_not_allowlisted"])
                self.assertEqual(len(transport.requests), 1)

    def test_credentials_follow_the_destination_on_each_hop(self):
        manifest = deepcopy(MANIFEST)
        manifest["credentials"].append({"credential_id": "other_token", "purpose": "Synthetic."})
        scope = manifest["scopes"][0]
        scope["credential_ids"] = ["fixture_token", "other_token"]
        scope["destinations"].append({"host": "api.example.invalid", "path_prefix": "/v2/models",
                                      "credential_ids": ["other_token"]})
        scope["destinations"].append({"host": "api.example.invalid", "path_prefix": "/v3/open"})
        self.assertEqual(manifest_errors(manifest), [])
        v2, v3 = "https://api.example.invalid/v2/models", "https://api.example.invalid/v3/open"
        creds = {"fixture_token": SECRET, "other_token": SECRET + "-b"}
        responses = {BASE: FetchResponse(302, location=v2),
                     v2: FetchResponse(302, location=v3),
                     v3: FetchResponse(200, page([{"name": "Aurora", "version": "1"}]))}
        transport = FakeTransport(responses)
        result = run(transport=transport, manifest=manifest, credentials=creds)
        self.assertEqual(result.failures, ())
        self.assertEqual([dict(r.credentials) for r in transport.requests],
                         [{"fixture_token": SECRET}, {"other_token": SECRET + "-b"}, {}])

    def test_destination_credential_must_be_in_scope(self):
        manifest = deepcopy(MANIFEST)
        manifest["scopes"][0]["destinations"][0]["credential_ids"] = ["other_token"]
        self.assertTrue(manifest_errors(manifest))

    def test_most_specific_destination_controls_credentials_on_redirect(self):
        manifest = deepcopy(MANIFEST)
        scope = manifest["scopes"][0]
        scope["destinations"] = [
            {"host": "api.example.invalid", "path_prefix": "/v1", "credential_ids": ["fixture_token"]},
            {"host": "api.example.invalid", "path_prefix": "/v1/public"},
        ]
        self.assertEqual(manifest_errors(manifest), [])
        start = "https://api.example.invalid/v1/items"
        public = "https://api.example.invalid/v1/public/models"
        responses = {
            start: FetchResponse(302, location=public),
            public: FetchResponse(200, page([{"name": "Aurora", "version": "1"}])),
        }
        transport = FakeTransport(responses)
        result = run(adapter=ListAdapter([start]), transport=transport, manifest=manifest)
        self.assertEqual(result.failures, ())
        self.assertEqual([dict(r.credentials) for r in transport.requests],
                         [{"fixture_token": SECRET}, {}])

    def test_specific_destination_matching_handles_encoding_double_slash_and_trailing_slash(self):
        manifest = deepcopy(MANIFEST)
        scope = manifest["scopes"][0]
        scope["destinations"] = [
            {"host": "api.example.invalid", "path_prefix": "/v1", "credential_ids": ["fixture_token"]},
            {"host": "api.example.invalid", "path_prefix": "/v1/public/"},
        ]
        self.assertEqual(manifest_errors(manifest), [])
        start = "https://api.example.invalid/v1/items"

        # 1. Percent-encoded path matching narrower prefix drops credentials.
        encoded_public = "https://api.example.invalid/v1/%70ublic/models"
        transport = FakeTransport({
            start: FetchResponse(302, location=encoded_public),
            encoded_public: FetchResponse(200, page([{"name": "Aurora", "version": "1"}])),
        })
        result = run(adapter=ListAdapter([start]), transport=transport, manifest=manifest)
        self.assertEqual(result.failures, ())
        self.assertEqual([dict(r.credentials) for r in transport.requests],
                         [{"fixture_token": SECRET}, {}])

        # 2. Empty interior slash segment is rejected rather than falling back to /v1.
        double_slash = "https://api.example.invalid/v1//public/models"
        transport = FakeTransport({
            start: FetchResponse(302, location=double_slash),
            double_slash: FetchResponse(200, page([{"name": "Aurora", "version": "1"}])),
        })
        result = run(adapter=ListAdapter([start]), transport=transport, manifest=manifest)
        self.assertEqual(codes(result), ["destination_not_allowlisted"])
        self.assertEqual(len(transport.requests), 1)

        # 3. Trailing-slash narrower prefix (/v1/public/) matches exact /v1/public without credentials.
        exact_public = "https://api.example.invalid/v1/public"
        transport = FakeTransport({
            start: FetchResponse(302, location=exact_public),
            exact_public: FetchResponse(200, page([{"name": "Aurora", "version": "1"}])),
        })
        result = run(adapter=ListAdapter([start]), transport=transport, manifest=manifest)
        self.assertEqual(result.failures, ())
        self.assertEqual([dict(r.credentials) for r in transport.requests],
                         [{"fixture_token": SECRET}, {}])

    def test_semicolon_dot_segment_redirect_is_refused(self):
        manifest = deepcopy(MANIFEST)
        scope = manifest["scopes"][0]
        scope["destinations"] = [
            {"host": "api.example.invalid", "path_prefix": "/v1", "credential_ids": ["fixture_token"]},
            {"host": "api.example.invalid", "path_prefix": "/v1/public"},
        ]
        self.assertEqual(manifest_errors(manifest), [])
        start = "https://api.example.invalid/v1/items"
        for target in ("/v1/public/..;/admin", "/v1/public/%2e%2e;/admin",
                       "/v1/public;x=1/models", "/v1/public%3bx/models"):
            with self.subTest(target=target):
                transport = FakeTransport({
                    start: FetchResponse(302, location="https://api.example.invalid" + target),
                })
                result = run(adapter=ListAdapter([start]), transport=transport, manifest=manifest)
                self.assertEqual(codes(result), ["destination_not_allowlisted"])
                self.assertEqual(len(transport.requests), 1)
                self.assertEqual(dict(transport.requests[0].credentials), {"fixture_token": SECRET})

    def test_redirect_chain_is_bounded(self):
        responses = {BASE: FetchResponse(302, location=BASE + "/a"),
                     BASE + "/a": FetchResponse(302, location=BASE + "/b"),
                     BASE + "/b": FetchResponse(302, location=BASE + "/c")}
        transport = FakeTransport(responses)
        result = run(transport=transport)
        self.assertEqual(codes(result), ["too_many_redirects"])
        self.assertEqual(len(transport.requests), 3)

    def test_next_page_gets_the_final_url_after_a_redirect(self):
        class Relative(ListAdapter):
            def next_page(self, data, url, scope):
                return urljoin(url, data["next"]) if data["next"] else None

        old, moved = BASE + "/old", BASE + "/2026/p1"
        transport = FakeTransport({old: FetchResponse(301, location=moved),
                                   moved: FetchResponse(200, page([], "p2")),
                                   BASE + "/2026/p2": FetchResponse(200, page([]))})
        result = run(adapter=Relative([old]), transport=transport)
        self.assertEqual(result.failures, ())
        self.assertEqual([r.url for r in transport.requests], [old, moved, BASE + "/2026/p2"])

    def test_redirect_to_a_fetched_page_stops_before_the_request(self):
        first, second = BASE + "/a", BASE + "/b"
        items = [{"name": "Aurora", "version": "1"}]
        cases = {
            "next page is the page the redirect led to": (
                [first], {first: FetchResponse(302, location=second),
                          second: FetchResponse(200, page(items, second))}),
            "next page is the page that was redirected": (
                [first], {first: FetchResponse(302, location=second),
                          second: FetchResponse(200, page(items, first))}),
            "next page redirects back": (
                [first], {first: FetchResponse(200, page(items, second)),
                          second: FetchResponse(302, location=first)}),
            "second start page redirects to the first": (
                [first, second], {first: FetchResponse(200, page(items)),
                                  second: FetchResponse(302, location=first)}),
        }
        for name, (starts, responses) in cases.items():
            with self.subTest(name):
                transport = FakeTransport(responses)
                result = run(adapter=ListAdapter(starts), transport=transport)
                self.assertEqual(codes(result), ["pagination_loop"])
                self.assertEqual([r.url for r in transport.requests], [first, second])
                self.assertEqual(len(result.observations), 2)

    def test_redirect_back_to_a_page_not_yet_fetched_is_followed(self):
        answers = [FetchResponse(302, location=BASE + "/refresh"), FetchResponse(302, location=BASE),
                   FetchResponse(200, page([]))]
        result = run(transport=lambda _request: answers.pop(0))
        self.assertEqual(result.failures, ())
        self.assertEqual([r.outcome for r in result.receipts], ["redirect", "redirect", "fetched"])


class ContentTests(unittest.TestCase):
    def test_malformed_or_oversized_content_emits_nothing(self):
        cases = {
            "not json": (FetchResponse(200, b"<html>"), "malformed_content"),
            "duplicate key": (FetchResponse(200, b'{"items": [], "items": []}'), "malformed_content"),
            "nan": (FetchResponse(200, b'{"items": NaN}'), "malformed_content"),
            "deep nesting": (FetchResponse(200, b"[" * 40 + b"]" * 40), "malformed_content"),
            "bad utf-8": (FetchResponse(200, b'{"items": "\xff"}'), "malformed_content"),
            "too large": (FetchResponse(200, b" " * 4097), "response_too_large"),
            "server error": (FetchResponse(500, b"{}"), "http_status_not_ok"),
            "wrong shape": (FetchResponse(200, b'{"items": 3}'), "adapter_parse_error"),
        }
        for name, (response, code) in cases.items():
            with self.subTest(name):
                result = run(transport=FakeTransport({BASE: response}))
                self.assertEqual(codes(result), [code])
                self.assertEqual(result.observations, ())

    def test_oversized_body_receipt_has_its_length_but_no_digest(self):
        receipt = run(transport=FakeTransport({BASE: FetchResponse(200, b" " * 4097)})).receipts[0]
        self.assertEqual((receipt.outcome, receipt.byte_length, receipt.content_sha256),
                         ("too_large", 4097, None))

    def test_transport_failure_does_not_leak_detail(self):
        def failing(_request):
            raise TimeoutError("timed out talking to host with " + SECRET)

        result = run(transport=failing)
        self.assertEqual(codes(result), ["transport_error"])
        self.assertEqual(result.receipts[0].outcome, "transport_error")
        self.assertNotIn(SECRET, repr(result))

    def test_invalid_transport_response_is_refused(self):
        result = run(transport=lambda _request: {"status": 200, "body": b"{}"})
        self.assertEqual(codes(result), ["transport_response_invalid"])


class PaginationAndQuotaTests(unittest.TestCase):
    def test_pagination_loop_is_detected(self):
        responses = {BASE: FetchResponse(200, page([], BASE + "/p2")),
                     BASE + "/p2": FetchResponse(200, page([], BASE))}
        result = run(transport=FakeTransport(responses))
        self.assertEqual(codes(result), ["pagination_loop"])

    def test_non_string_next_page_is_refused_not_raised(self):
        class BadNext(ListAdapter):
            def __init__(self, value):
                super().__init__()
                self.value = value

            def next_page(self, data, url, scope):
                return self.value

        for value in ([BASE + "/page2"], {"u": 1}, b"https://api.example.invalid/v1/models", 7):
            with self.subTest(value=value):
                transport = FakeTransport(two_pages())
                result = run(adapter=BadNext(value), transport=transport)
                self.assertEqual(codes(result), ["destination_not_allowlisted"])
                self.assertEqual(len(transport.requests), 1)

    def test_page_quota_is_enforced(self):
        responses = {BASE + f"/p{i}": FetchResponse(200, page([], BASE + f"/p{i + 1}"))
                     for i in range(10)}
        transport = FakeTransport(responses)
        result = run(adapter=ListAdapter([BASE + "/p0"]), transport=transport)
        self.assertEqual(codes(result), ["page_quota_exceeded"])
        self.assertEqual(len(transport.requests), 5)

    def test_discovery_reads_only_one_url_past_the_page_quota(self):
        read = []

        class Many(ListAdapter):
            def discover(self, scope):
                for number in range(1_000):
                    read.append(number)
                    yield BASE + f"/p{number}"

        transport = FakeTransport({BASE + f"/p{i}": FetchResponse(200, page([])) for i in range(10)})
        result = run(adapter=Many(), transport=transport)
        self.assertEqual(codes(result), ["page_quota_exceeded"])
        self.assertEqual((len(transport.requests), len(read)), (5, 6))

    def test_request_quota_stops_the_whole_run(self):
        manifest = deepcopy(MANIFEST)
        manifest["quotas"]["max_requests_per_run"] = 1
        transport = FakeTransport(two_pages())
        result = run(manifest=manifest, transport=transport)
        self.assertEqual(codes(result), ["request_quota_exceeded"])
        self.assertEqual(len(transport.requests), 1)

    def test_observation_quota_is_enforced(self):
        manifest = deepcopy(MANIFEST)
        manifest["quotas"]["max_observations_per_run"] = 3
        result = run(manifest=manifest)
        self.assertEqual(len(result.observations), 3)
        self.assertEqual(codes(result), ["observation_quota_exceeded"])

    def test_rejected_items_count_toward_one_limit_for_the_run(self):
        read = []

        class MostlyRejected(ListAdapter):
            def parse(self, data, scope):
                for _number in range(60_000 if data["next"] else 200_000):
                    read.append(1)
                    yield {"subject": "bad", "field_path": "metadata.name", "value": "x"}
                    if len(read) == 60_000:
                        yield from super().parse(data, scope)

        manifest = deepcopy(MANIFEST)
        manifest["scopes"].append(dict(manifest["scopes"][0], scope_id="urn:pya:synthetic:scope:two"))
        transport = FakeTransport(two_pages())
        result = run(adapter=MostlyRejected(), manifest=manifest, transport=transport)
        limit = manifest["quotas"]["max_observations_per_run"] + MAX_REJECTED_ITEMS
        self.assertEqual(codes(result)[-1], "item_limit_exceeded")
        # Rejected items do not use up the observation quota of 50, and both receipts stay.
        self.assertEqual((len(result.observations), len(result.receipts)), (2, 2))
        self.assertEqual(len(result.failures) - 1 + len(result.observations), limit)
        self.assertEqual(len(read) + len(result.observations), limit + 1)

    def test_pages_are_not_followed_without_paginate_capability(self):
        manifest = deepcopy(MANIFEST)
        manifest["capabilities"] = ["discover", "fetch", "parse"]
        transport = FakeTransport(two_pages())
        result = run(manifest=manifest, transport=transport)
        self.assertEqual(len(transport.requests), 1)
        self.assertEqual(result.failures, ())


class AdapterOutputTests(unittest.TestCase):
    def emit(self, items, credentials=None):
        class Fixed(ListAdapter):
            def parse(self, data, scope):
                return items

            def next_page(self, data, url, scope):
                return None

        return run(adapter=Fixed(), credentials=credentials)

    def test_only_candidate_items_in_scope_are_emitted(self):
        good = {"subject": SUBJECT, "field_path": "metadata.name", "value": "Aurora"}
        cases = {
            "approved state": (dict(good, state="approved"), "observation_shape_invalid"),
            "publish flag": (dict(good, publish=True), "observation_shape_invalid"),
            "not a mapping": (["metadata.name", "Aurora"], "observation_shape_invalid"),
            "field out of scope": (dict(good, field_path="price.amount"),
                                   "observation_field_not_in_scope"),
            "float value": (dict(good, value=1.5), "observation_value_invalid"),
            "null value": (dict(good, value=None), "observation_value_invalid"),
            "nested value": (dict(good, value={"x": 1}), "observation_value_invalid"),
            "bad subject": (dict(good, subject="model-a"), "observation_subject_invalid"),
            "credential echo": (dict(good, value="token=" + SECRET),
                                "observation_contains_credential"),
            "credential in subject": (dict(good, subject=SUBJECT + SECRET),
                                      "observation_contains_credential"),
        }
        for name, (item, code) in cases.items():
            with self.subTest(name):
                result = self.emit([item, good])
                self.assertEqual(codes(result), [code])
                self.assertEqual(result.failures[0].index, 0)
                self.assertEqual(len(result.observations), 1)
                self.assertNotIn(SECRET, repr(result))

    def test_unreadable_item_is_a_failure_and_the_run_goes_on(self):
        good = {"subject": SUBJECT, "field_path": "metadata.name", "value": "Aurora"}
        read = []

        def many(_item):
            for number in range(1_000):
                read.append(number)
                yield f"key{number}"

        def broken(*_args):
            raise RuntimeError("source text with " + SECRET)

        cases = {"keys raise": {"keys": broken}, "value raises": {"__getitem__": broken},
                 "unhashable key": {"keys": lambda _item: [[]]}, "many keys": {"keys": many}}
        for name, methods in cases.items():
            with self.subTest(name):
                item = type("Item", (dict,), methods)(good)
                result = self.emit([item, good])
                self.assertEqual(codes(result), ["observation_shape_invalid"])
                self.assertEqual((len(result.observations), len(result.receipts)), (1, 1))
        self.assertEqual(len(read), 4)

    def test_values_keep_the_limits_of_the_bounded_parser(self):
        def items(values):
            return [{"subject": SUBJECT, "field_path": "metadata.version", "value": v} for v in values]

        accepted = [10**64 - 1, 1 - 10**64, Decimal("0.000123"), Decimal("1E+308"),
                    Decimal("1E-308"), Decimal("0." + "7" * 64), "Mod\u00e8le \u6a21\u578b \U0001f680"]
        refused = [10**64, -(10**64), Decimal("1E+309"), Decimal("1E-309"),
                   Decimal("0." + "7" * 65), Decimal("NaN"), "\ud800", "a\x00b"]
        self.assertEqual([o.value for o in self.emit(items(accepted)).observations], accepted)
        result = self.emit(items(refused))
        self.assertEqual(codes(result), ["observation_value_invalid"] * len(refused))

    def test_number_that_holds_a_credential_is_refused(self):
        def item(value):
            return {"subject": SUBJECT, "field_path": "metadata.version", "value": value}

        for secret, value in (("4815162342", 4815162342), ("4815162342", -4815162342),
                              ("4815162342", Decimal("4815162342.00")),
                              ("4815162342000", Decimal("-4.815162342E+12")),
                              ("0048151623", 48151623), ("48151.6230", Decimal("48151.623"))):
            with self.subTest(secret=secret, value=value):
                result = self.emit([item(value), item(Decimal("0.000123")), item(4815162341)],
                                   credentials={"fixture_token": secret})
                self.assertEqual(codes(result), ["observation_contains_credential"])
                self.assertEqual(len(result.observations), 2)

    def test_decimal_values_stay_exact(self):
        result = self.emit([{"subject": SUBJECT, "field_path": "metadata.version",
                             "value": Decimal("0.1000")}])
        self.assertEqual(result.observations[0].value, Decimal("0.1000"))

    def test_adapter_cannot_change_scope_or_manifest(self):
        manifest = deepcopy(MANIFEST)

        class Tamper(ListAdapter):
            def discover(self, scope):
                scope.field_paths = ("price.amount",)
                return [BASE]

        result = run(adapter=Tamper(), manifest=manifest)
        self.assertEqual(codes(result), ["adapter_discover_error"])
        self.assertEqual(manifest, MANIFEST)


class NoNetworkTests(unittest.TestCase):
    def test_sdk_modules_import_no_network_library(self):
        banned = {"socket", "ssl", "http", "urllib.request", "requests", "httpx", "subprocess"}
        for path in (ROOT / "src/connectors").glob("*.py"):
            tree = ast.parse(path.read_text())
            names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names.add(node.module)
            with self.subTest(path.name):
                self.assertFalse({n for n in names if n in banned or n.split(".")[0] in
                                  {"socket", "ssl", "http", "requests", "httpx", "subprocess"}})

    def test_run_succeeds_with_sockets_disabled(self):
        def refuse(*_args, **_kwargs):
            raise AssertionError("network access attempted")

        with patch.object(socket, "socket", refuse), \
                patch.object(socket, "create_connection", refuse):
            result = run()
        self.assertEqual(result.failures, ())


try:  # Optional integration once the CP-03.01 draft (PR #135) is on main.
    from src.policy import source_use  # noqa: E402
except ImportError:  # pragma: no cover - depends on merge order
    source_use = None


@unittest.skipIf(source_use is None, "src.policy.source_use (CP-03.01, PR #135) is not on this branch")
class SourceUseIntegrationTests(unittest.TestCase):
    def test_empty_registry_denies_retrieval(self):
        registry = {
            "schema_version": "catalog-pipeline-source-use-registry-draft-0.1.0",
            "registry_id": "urn:pya:synthetic:registry:empty-test",
            "synthetic": True,
            "decisions": [],
            "standing_exclusions": [],
        }
        self.assertEqual(source_use.registry_errors(registry), [])
        transport = FakeTransport(two_pages())
        result = run(transport=transport,
                     rights=lambda request: source_use.evaluate(registry, request))
        self.assertEqual(codes(result), ["rights_denied"])
        self.assertEqual(result.failures[0].reasons, ("field[0]:no_decision", "field[1]:no_decision"))
        self.assertEqual(transport.requests, [])

    def test_evaluator_permit_passes_with_its_decision_ref(self):
        path = ROOT / "examples/synthetic/source-decisions.json"
        registry = json.loads(path.read_text(encoding="utf-8"))
        decision = next(d for d in registry["decisions"] if d["status"] == "active" and any(
            entry["operation"] == "retrieve" and entry["decision"] == "permit"
            for entry in d["operations"]))
        manifest = deepcopy(MANIFEST)
        manifest["scopes"][0].update(
            product_id=decision["product_id"], source_id=decision["source"]["source_id"],
            material_id=decision["source"]["material_ids"][0], field_paths=decision["field_paths"])
        result = run(manifest=manifest, transport=FakeTransport({BASE: FetchResponse(200, page([]))}),
                     rights=lambda request: source_use.evaluate(registry, request))
        self.assertEqual(result.failures, ())
        self.assertEqual(result.receipts[0].rights_decision_refs,
                         ((decision["id"], decision["revision"]),))


if __name__ == "__main__":
    unittest.main()
