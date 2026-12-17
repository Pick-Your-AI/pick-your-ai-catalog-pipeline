"""Offline positive and negative tests for #193 fixture response classification.

Every probe is a recorded fictional response; nothing here opens a connection.
"""
import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.reconciliation.link_response import (  # noqa: E402
    RECEIPT_KEYS, REASONS, RESULTS, FixtureTransport, LinkResponseError, classify_link_response,
)

TARGET = "https://example.invalid/docs/spec"
NEW = "https://example.invalid/docs/spec-v2"
SENTINEL = "FICTIONAL_SIGNED_SENTINEL_9214"
SHA_A = "a" * 64
SHA_B = "b" * 64


def config(**changes):
    base = {"max_redirects": 3, "max_retries": 2, "max_retry_after_seconds": 120,
            "max_response_bytes": 1_000_000, "timeout_seconds": 10,
            "allow_get_fallback": True, "allowed_destinations": ["https://example.invalid/docs/"]}
    base.update(changes)
    return base


def ok(**extra):
    return {"status": 200, **extra}


def redirect(status, location):
    return {"status": status, "headers": {"location": location}}


class LinkResponseTests(unittest.TestCase):
    def classify(self, script, **overrides):
        transport = overrides.pop("transport", None) or FixtureTransport(script)
        args = {"observation_id": "urn:pya:synthetic:check-1", "checked_at": "2026-12-16T00:00:00Z",
                "url": TARGET, "enrollment": "fixture_only", "config": config(), "transport": transport}
        args.update(overrides)
        receipt = classify_link_response(**args)
        self.assertEqual(set(receipt), RECEIPT_KEYS)
        self.assertIn(receipt["result"], RESULTS)
        self.assertIn(receipt["reason"], REASONS)
        self.assertIs(receipt["synthetic"], True)
        self.assertIs(receipt["publication_eligible"], False)
        self.assertIs(receipt["claim_confirmed"], False)
        self.assertNotIn(SENTINEL, repr(receipt))
        return receipt, transport

    # Successful and moved responses

    def test_success_is_reachability_only(self):
        receipt, transport = self.classify({("HEAD", TARGET): [ok()]})
        self.assertEqual((receipt["result"], receipt["reason"], receipt["http_status"]), ("reachable", "ok", 200))
        self.assertEqual(transport.calls, [("HEAD", TARGET)])
        self.assertFalse(receipt["retry_eligible"])
        self.assertIsNone(receipt["redirect_destination"])

    def test_permanent_redirect_to_permitted_destination_is_moved_and_redacted(self):
        script = {("HEAD", TARGET): [redirect(301, NEW + "?sig=" + SENTINEL + "#frag")],
                  ("HEAD", NEW): [ok()]}
        receipt, transport = self.classify(script)
        self.assertEqual((receipt["result"], receipt["reason"]), ("moved", "permanent_redirect"))
        self.assertEqual(receipt["redirect_destination"], NEW)
        self.assertTrue(receipt["query_redacted"])
        self.assertEqual(receipt["redirect_hops"], 1)
        self.assertEqual(transport.calls, [("HEAD", TARGET), ("HEAD", NEW)])
        self.assertEqual(receipt["url"], TARGET)  # the original locator is never rewritten

    def test_relative_and_temporary_redirect_stays_reachable(self):
        script = {("HEAD", TARGET): [redirect(302, "/docs/mirror")],
                  ("HEAD", "https://example.invalid/docs/mirror"): [redirect(307, "/docs/mirror-2")],
                  ("HEAD", "https://example.invalid/docs/mirror-2"): [ok()]}
        receipt, _ = self.classify(script)
        self.assertEqual((receipt["result"], receipt["redirect_hops"]), ("reachable", 2))
        self.assertEqual(receipt["redirect_destination"], "https://example.invalid/docs/mirror-2")
        self.assertFalse(receipt["query_redacted"])

    def test_mixed_chain_with_permanent_hop_is_moved(self):
        script = {("HEAD", TARGET): [redirect(302, NEW)],
                  ("HEAD", NEW): [redirect(308, "/docs/final")],
                  ("HEAD", "https://example.invalid/docs/final"): [ok()]}
        self.assertEqual(self.classify(script)[0]["result"], "moved")

    def test_redirect_to_missing_destination_reports_final_absence(self):
        script = {("HEAD", TARGET): [redirect(301, NEW)], ("HEAD", NEW): [{"status": 404}]}
        receipt, _ = self.classify(script)
        self.assertEqual((receipt["result"], receipt["reason"], receipt["redirect_destination"]),
                         ("absent", "not_found", NEW))

    # Disallowed destinations, loops and budgets

    def test_disallowed_destinations_are_held_and_never_probed_or_recorded(self):
        for location in ("https://elsewhere.invalid/docs/x", "http://example.invalid/docs/x",
                         "https://user:" + SENTINEL + "@example.invalid/docs/x",
                         "https://example.invalid:8443/docs/x", "https://example.invalid/private/x",
                         "https://example.invalid/docs/../private/x", "//elsewhere.invalid/docs/x",
                         "ftp://example.invalid/docs/x", "javascript:alert(1)", "/docs/x y",
                         "https://example.invalid\\@elsewhere.invalid/docs/x", "https://[::1/docs"):
            with self.subTest(location=location):
                receipt, transport = self.classify({("HEAD", TARGET): [redirect(301, location)]})
                self.assertEqual((receipt["result"], receipt["reason"]), ("policy_hold", "disallowed_destination"))
                self.assertIsNone(receipt["redirect_destination"])
                self.assertEqual(transport.calls, [("HEAD", TARGET)])
                self.assertFalse(receipt["retry_eligible"])

    def test_no_permitted_destinations_means_no_redirect_is_followed(self):
        receipt, _ = self.classify({("HEAD", TARGET): [redirect(301, NEW)]},
                                   config=config(allowed_destinations=[]))
        self.assertEqual(receipt["result"], "policy_hold")

    def test_redirect_loop_needs_review(self):
        script = {("HEAD", TARGET): [redirect(302, NEW)], ("HEAD", NEW): [redirect(302, TARGET)]}
        receipt, transport = self.classify(script)
        self.assertEqual((receipt["result"], receipt["reason"]), ("needs_review", "redirect_loop"))
        self.assertEqual(len(transport.calls), 2)
        self.assertFalse(receipt["retry_eligible"])

    def test_redirect_budget_is_enforced(self):
        script = {("HEAD", TARGET): [redirect(301, "/docs/a")],
                  ("HEAD", "https://example.invalid/docs/a"): [redirect(301, "/docs/b")],
                  ("HEAD", "https://example.invalid/docs/b"): [ok()]}
        receipt, transport = self.classify(script, config=config(max_redirects=1))
        self.assertEqual((receipt["result"], receipt["reason"]), ("needs_review", "redirect_budget_exceeded"))
        self.assertEqual(len(transport.calls), 2)
        receipt, _ = self.classify({("HEAD", TARGET): [redirect(301, NEW)]}, config=config(max_redirects=0))
        self.assertEqual(receipt["reason"], "redirect_budget_exceeded")

    def test_redirect_without_location_needs_review(self):
        receipt, _ = self.classify({("HEAD", TARGET): [{"status": 301}]})
        self.assertEqual((receipt["result"], receipt["reason"]), ("needs_review", "redirect_without_location"))

    # HEAD rejection

    def test_head_rejection_uses_one_permitted_get_fallback(self):
        for rejected in (405, 501):
            with self.subTest(status=rejected):
                script = {("HEAD", TARGET): [{"status": rejected}], ("GET", TARGET): [ok(body_bytes=10)]}
                receipt, transport = self.classify(script)
                self.assertEqual(receipt["result"], "reachable")
                self.assertTrue(receipt["get_fallback_used"])
                self.assertEqual(transport.calls, [("HEAD", TARGET), ("GET", TARGET)])
                self.assertEqual([a["outcome"] for a in receipt["attempts"]], ["head_rejected", "reachable"])

    def test_head_rejection_without_permitted_fallback_is_held(self):
        receipt, transport = self.classify({("HEAD", TARGET): [{"status": 405}]},
                                           config=config(allow_get_fallback=False))
        self.assertEqual((receipt["result"], receipt["reason"]), ("policy_hold", "head_rejected_no_fallback"))
        self.assertEqual(transport.calls, [("HEAD", TARGET)])

    def test_get_fallback_is_not_repeated(self):
        script = {("HEAD", TARGET): [{"status": 405}], ("GET", TARGET): [{"status": 405}]}
        receipt, transport = self.classify(script)
        self.assertEqual((receipt["result"], receipt["reason"]), ("needs_review", "unexpected_status"))
        self.assertEqual(len(transport.calls), 2)

    # Client errors

    def test_access_and_absence_statuses_are_not_retried(self):
        for status, result, reason in ((401, "denied", "access_denied"), (403, "denied", "access_denied"),
                                       (404, "absent", "not_found"), (410, "absent", "gone")):
            with self.subTest(status=status):
                receipt, transport = self.classify({("HEAD", TARGET): [{"status": status}]},
                                                   config=config(max_retries=5))
                self.assertEqual((receipt["result"], receipt["reason"]), (result, reason))
                self.assertEqual((len(transport.calls), receipt["retries_used"]), (1, 0))
                self.assertFalse(receipt["retry_eligible"])

    def test_unexpected_statuses_need_review(self):
        for status in (100, 204, 300, 304, 400, 418):
            with self.subTest(status=status):
                script = {("HEAD", TARGET): [{"status": status}]}
                receipt, _ = self.classify(script)
                if status == 204:
                    self.assertEqual(receipt["result"], "reachable")
                else:
                    self.assertEqual((receipt["result"], receipt["reason"]), ("needs_review", "unexpected_status"))

    # Rate limits, outages, timeouts and retry bounds

    def test_rate_limit_within_budget_retries_then_succeeds(self):
        script = {("HEAD", TARGET): [{"status": 429, "headers": {"retry-after": "30"}}, ok()]}
        receipt, transport = self.classify(script)
        self.assertEqual((receipt["result"], receipt["retries_used"]), ("reachable", 1))
        self.assertIsNone(receipt["retry_after_seconds"])
        self.assertEqual(len(transport.calls), 2)

    def test_rate_limit_beyond_budget_is_deferred_without_retry(self):
        script = {("HEAD", TARGET): [{"status": 429, "headers": {"retry-after": "3600"}}]}
        receipt, transport = self.classify(script)
        self.assertEqual((receipt["result"], receipt["reason"]), ("rate_limited", "retry_after_exceeds_budget"))
        self.assertEqual((receipt["retry_after_seconds"], receipt["retry_eligible"]), (3600, True))
        self.assertEqual(len(transport.calls), 1)

    def test_unparsed_retry_after_is_unknown_not_zero(self):
        for header in ("Wed, 21 Oct 2026 07:28:00 GMT", "-1", "1.5", "9999999"):
            with self.subTest(header=header):
                script = {("HEAD", TARGET): [{"status": 429, "headers": {"retry-after": header}}] * 3}
                receipt, _ = self.classify(script)
                self.assertEqual((receipt["result"], receipt["retry_after_seconds"]), ("rate_limited", None))

    def test_transient_failures_stop_at_retry_budget(self):
        cases = (({"status": 429}, "rate_limited"), ({"status": 503}, "unavailable"),
                 ({"status": 500}, "unavailable"), ({"timeout": True}, "timeout"))
        for response, result in cases:
            for retries in (0, 2):
                with self.subTest(result=result, retries=retries):
                    script = {("HEAD", TARGET): [response] * (retries + 1)}
                    receipt, transport = self.classify(script, config=config(max_retries=retries))
                    self.assertEqual((receipt["result"], receipt["reason"]), (result, "retry_budget_exhausted"))
                    self.assertEqual(len(transport.calls), retries + 1)
                    self.assertEqual(receipt["retries_used"], retries)
                    self.assertTrue(receipt["retry_eligible"])

    def test_transient_outage_then_success_within_budget(self):
        for first in ({"status": 502}, {"timeout": True}):
            with self.subTest(first=first):
                receipt, _ = self.classify({("HEAD", TARGET): [first, ok()]})
                self.assertEqual((receipt["result"], receipt["retries_used"]), ("reachable", 1))
                self.assertFalse(receipt["retry_eligible"])
                self.assertEqual(len(receipt["attempts"]), 2)

    def test_retry_budget_is_shared_across_redirect_hops(self):
        script = {("HEAD", TARGET): [{"status": 503}, redirect(302, NEW)],
                  ("HEAD", NEW): [{"status": 503}, ok()]}
        receipt, transport = self.classify(script, config=config(max_retries=1))
        self.assertEqual((receipt["result"], receipt["retries_used"]), ("unavailable", 1))
        self.assertEqual(len(transport.calls), 3)

    # Soft 404, login pages, size and changed evidence

    def test_soft_404_and_login_pages_need_review(self):
        cases = ((ok(text="Sorry, page not found."), "soft_404"),
                 (ok(text="Please sign in. Password:"), "login_page"))
        for response, reason in cases:
            with self.subTest(reason=reason):
                script = {("HEAD", TARGET): [{"status": 405}], ("GET", TARGET): [response]}
                receipt, _ = self.classify(script)
                self.assertEqual((receipt["result"], receipt["reason"]), ("needs_review", reason))
                self.assertFalse(receipt["retry_eligible"])

    def test_redirect_to_login_path_needs_review(self):
        script = {("HEAD", TARGET): [redirect(302, "/docs/login?next=" + SENTINEL)],
                  ("HEAD", "https://example.invalid/docs/login"): [ok()]}
        receipt, _ = self.classify(script)
        self.assertEqual((receipt["result"], receipt["reason"]), ("needs_review", "login_page"))
        self.assertTrue(receipt["query_redacted"])

    def test_links_in_text_are_not_followed(self):
        script = {("HEAD", TARGET): [{"status": 405}],
                  ("GET", TARGET): [ok(text="See https://example.invalid/docs/other for more.")]}
        receipt, transport = self.classify(script)
        self.assertEqual(receipt["result"], "reachable")
        self.assertEqual(transport.calls, [("HEAD", TARGET), ("GET", TARGET)])

    def test_oversized_response_needs_review(self):
        script = {("HEAD", TARGET): [ok(body_bytes=2_000_001)]}
        receipt, _ = self.classify(script, config=config(max_response_bytes=2_000_000))
        self.assertEqual((receipt["result"], receipt["reason"]), ("needs_review", "response_too_large"))

    def test_changed_digest_routes_to_change_review_and_never_confirms(self):
        receipt, _ = self.classify({("HEAD", TARGET): [ok(sha256=SHA_B)]}, expected_sha256=SHA_A)
        self.assertEqual(receipt["result"], "reachable")
        self.assertTrue(receipt["change_review_required"])
        self.assertFalse(receipt["claim_confirmed"])
        for observed in (SHA_A, None):
            response = ok(sha256=observed) if observed else ok()
            receipt, _ = self.classify({("HEAD", TARGET): [response]}, expected_sha256=SHA_A)
            self.assertFalse(receipt["change_review_required"])
            self.assertFalse(receipt["claim_confirmed"])

    # Recovery

    def test_recovery_after_a_previous_failure(self):
        for previous in ("unavailable", "timeout", "denied", "absent", "rate_limited", "needs_review"):
            with self.subTest(previous=previous):
                receipt, _ = self.classify({("HEAD", TARGET): [ok()]}, previous_result=previous)
                self.assertTrue(receipt["recovered"])
        for previous in (None, "reachable", "moved", "policy_hold"):
            with self.subTest(previous=previous):
                receipt, _ = self.classify({("HEAD", TARGET): [ok()]}, previous_result=previous)
                self.assertFalse(receipt["recovered"])
        receipt, _ = self.classify({("HEAD", TARGET): [{"status": 404}]}, previous_result="unavailable")
        self.assertFalse(receipt["recovered"])

    # Enrollment and fail-closed input handling

    def test_unenrolled_targets_are_held_without_any_probe(self):
        for enrollment in ("policy_hold", "excluded_non_fixture", "permit", ""):
            with self.subTest(enrollment=enrollment):
                receipt, transport = self.classify({("HEAD", TARGET): [ok()]}, enrollment=enrollment)
                self.assertEqual((receipt["result"], receipt["reason"]), ("policy_hold", "not_enrolled"))
                self.assertEqual((transport.calls, receipt["attempts"]), ([], []))

    def test_only_the_offline_fixture_transport_is_accepted(self):
        class LiveLooking(FixtureTransport):
            __slots__ = ()

        script = {("HEAD", TARGET): [ok()]}
        for transport in (LiveLooking(script), lambda method, url: ok(), object()):
            with self.subTest(transport=type(transport).__name__), self.assertRaises(LinkResponseError):
                classify_link_response(observation_id="urn:pya:synthetic:x", checked_at="2026-12-16T00:00:00Z",
                                       url=TARGET, enrollment="fixture_only", config=config(),
                                       transport=transport)

    def test_invalid_inputs_fail_closed_without_echoing_them(self):
        bad_args = [("observation_id", "urn:pya:real:" + SENTINEL), ("observation_id", None),
                    ("checked_at", "2026-02-30T00:00:00Z"), ("checked_at", SENTINEL),
                    ("url", TARGET + "?token=" + SENTINEL), ("url", "https://user:pw@example.invalid/x"),
                    ("url", "https://example.com/docs"), ("url", TARGET + "#frag"),
                    ("expected_sha256", SENTINEL), ("previous_result", "verified_claim"),
                    ("enrollment", None)]
        bad_configs = [{k: v for k, v in config().items() if k != "max_retries"},
                       {**config(), "extra": 1}, config(max_retries=True), config(max_retries=-1),
                       config(max_retries=6), config(max_redirects=11), config(max_response_bytes=0),
                       config(max_retry_after_seconds=1.5), config(timeout_seconds=None),
                       config(allow_get_fallback="yes"), config(allowed_destinations="https://example.invalid/"),
                       config(allowed_destinations=["https://example.com/"]),
                       config(allowed_destinations=["https://example.invalid/docs"]),
                       config(allowed_destinations=["https://example.invalid/docs/?" + SENTINEL]),
                       config(allowed_destinations=["https://example.invalid/"] * 33)]
        cases = [{name: value} for name, value in bad_args] + [{"config": c} for c in bad_configs]
        for overrides in cases:
            with self.subTest(overrides=sorted(overrides)):
                with self.assertRaises(LinkResponseError) as ctx:
                    self.classify({("HEAD", TARGET): [ok()]}, **overrides)
                self.assertNotIn(SENTINEL, str(ctx.exception))
                self.assertIsNone(ctx.exception.__cause__)

    def test_fixture_transport_rejects_malformed_scripts(self):
        bad_scripts = [{}, [], {("POST", TARGET): [ok()]}, {(1, TARGET): [ok()]}, {("HEAD",): [ok()]},
                       {("HEAD", TARGET + "?q=1"): [ok()]}, {("HEAD", TARGET): []},
                       {("HEAD", TARGET): [ok()] * 17}, {("HEAD", TARGET): [{"status": 600}]},
                       {("HEAD", TARGET): [{"status": True}]}, {("HEAD", TARGET): [{"timeout": True, "status": 200}]},
                       {("HEAD", TARGET): [{"status": 200, "cookies": SENTINEL}]},
                       {("HEAD", TARGET): [{"status": 200, "headers": {"set-cookie": SENTINEL}}]},
                       {("HEAD", TARGET): [{"status": 200, "text": "x" * 2049}]},
                       {("HEAD", TARGET): [{"status": 200, "sha256": "ABC"}]}]
        for script in bad_scripts:
            with self.subTest(script=repr(script)[:60]), self.assertRaises(LinkResponseError) as ctx:
                FixtureTransport(script)
            self.assertNotIn(SENTINEL, str(ctx.exception))

    def test_exhausted_or_missing_fixture_is_an_authoring_error(self):
        with self.assertRaises(LinkResponseError):
            self.classify({("HEAD", TARGET): [{"status": 503}]}, config=config(max_retries=1))
        with self.assertRaises(LinkResponseError):
            self.classify({("HEAD", TARGET): [redirect(301, NEW)]})

    def test_classification_is_deterministic_and_does_not_mutate_the_script(self):
        script = {("HEAD", TARGET): [redirect(301, NEW + "?sig=" + SENTINEL)], ("HEAD", NEW): [ok()]}
        original = copy.deepcopy(script)
        first, _ = self.classify(script)
        second, _ = self.classify(script)
        self.assertEqual(first, second)
        self.assertEqual(script, original)


if __name__ == "__main__":
    unittest.main()
