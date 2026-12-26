"""Synthetic tests for the CP-03.02 acquisition gate. No network, no real source."""
import unittest

from src.policy.acquisition_gate import Gate, Rule, scrub_url

U = "urn:pya:synthetic:"
BASE = "https://example.invalid/synthetic/alpha"


class Verdict:
    def __init__(self, allowed):
        self.allowed = allowed


class Sink:
    def __init__(self):
        self.data = {}

    def put(self, key, body, meta):
        self.data[key] = (body, meta)

    def items(self):
        return [(k, m) for k, (_, m) in self.data.items()]

    def delete(self, key):
        return self.data.pop(key, None) is not None


def rule(**changes):
    base = dict(source_id=U + "source:alpha", material_id=U + "material:page",
                url_prefixes=(BASE,), data_category="public_page", max_requests=2,
                window_seconds=60, cache_allowed=False, attribution="Synthetic Alpha",
                storage_class="restricted", access_role="synthetic-reviewer",
                retention_seconds=100)
    base.update(changes)
    return Rule(**base)


def req(**changes):
    base = {"source_id": U + "source:alpha", "material_id": U + "material:page",
            "product_id": U + "product:p", "field_path": "identity.name",
            "url": BASE + "/page", "as_of": "2026-01-01T00:00:00Z", "production": False,
            "data_category": "public_page", "credentialed": False, "store": True}
    base.update(changes)
    return base


class Harness:
    def __init__(self, allow=("retrieve", "store"), rules=None, now=1000):
        self.allow, self.now, self.sink, self.fetched, self.seen = set(allow), now, Sink(), [], []
        self.gate = Gate(rules or [rule()], self.decide, self.fetch, self.sink, lambda: self.now)

    def decide(self, r):
        self.seen.append(r["operation"])
        return Verdict(r["operation"] in self.allow)

    def fetch(self, url):
        self.fetched.append(url)
        return b"synthetic body"


class GateTest(unittest.TestCase):
    def test_allowed_request_sends_and_stores_with_retention(self):
        h = Harness()
        out = h.gate.request(req())
        self.assertEqual(out.status, "sent")
        self.assertEqual(h.fetched, [BASE + "/page"])
        self.assertEqual(out.evidence["expires_at"], "1970-01-01T00:18:20Z")
        self.assertEqual(out.evidence["storage_class"], "restricted")
        self.assertEqual(out.evidence["access_role"], "synthetic-reviewer")
        self.assertEqual(out.evidence["attribution"], "Synthetic Alpha")
        self.assertEqual(len(h.sink.data), 1)

    def test_denied_or_unknown_retrieval_makes_zero_calls(self):
        h = Harness(allow=())
        self.assertEqual(h.gate.request(req()).reasons, ("retrieve_not_permitted",))
        self.assertEqual((h.fetched, h.gate.outbound_calls, h.sink.data), ([], 0, {}))

    def test_decide_error_denies(self):
        def boom(_):
            raise RuntimeError("secret detail")
        h = Harness()
        h.gate._decide = boom
        out = h.gate.request(req())
        self.assertEqual((out.status, h.gate.outbound_calls), ("denied", 0))
        self.assertNotIn("secret", str(h.gate.log))

    def test_request_shape_and_url_rules(self):
        bad = [req(url="http://example.invalid/synthetic/alpha/p"),
               req(url="https://user:pw@example.invalid/synthetic/alpha/p"),
               req(url="https://example.invalid:8443/synthetic/alpha/page"),
               req(url="https://example.invalid:443/synthetic/alpha/page"),
               req(url="https://example.invalid:notaport/synthetic/alpha/page"),
               req(url="https://example.invalid:/synthetic/alpha/page"),
               req(url="https://example.invalid/synthetic/alpha/page\n"),
               req(url=BASE + "/p?token=abc"), req(url=BASE + "/p#x"), req(url=5),
               req(source_id=["bad"]), req(material_id={"bad": 1}),
               req(product_id=123), req(field_path=["a"]), req(data_category=None),
               req(as_of="yesterday"), req(production="no"), {"source_id": "x"}, "text"]
        for r in bad:
            h = Harness()
            out = h.gate.request(r)
            self.assertEqual(out.status, "denied", r)
            self.assertEqual(out.reasons, ("request_shape_invalid",), r)
            self.assertEqual(h.gate.outbound_calls, 0)
        self.assertEqual(scrub_url("https://example.invalid:8443/a/b"), "https://example.invalid:8443/a/b")

    def test_scope_category_and_credentials(self):
        cases = [(req(url="https://example.invalid/synthetic/alphabet/p"), "url_out_of_scope"),
                 (req(url="https://example.invalid/other"), "url_out_of_scope"),
                 (req(data_category="account_data"), "data_category_mismatch"),
                 (req(credentialed=True), "credentialed_access_not_authorized"),
                 (req(source_id=U + "source:none"), "no_rule")]
        for r, code in cases:
            h = Harness()
            self.assertEqual(h.gate.request(r).reasons, (code,))
            self.assertEqual(h.gate.outbound_calls, 0)

    def test_storage_needs_store_permission_and_retention(self):
        h = Harness(allow=("retrieve",))
        self.assertEqual(h.gate.request(req()).reasons, ("store_not_permitted",))
        self.assertEqual(h.gate.outbound_calls, 0)
        h = Harness(rules=[rule(retention_seconds=None)])
        self.assertEqual(h.gate.request(req()).reasons, ("retention_not_authorized",))
        h = Harness(rules=[rule(storage_class=None)])
        self.assertEqual(h.gate.request(req()).reasons, ("retention_not_authorized",))
        h = Harness(allow=("retrieve",))
        self.assertEqual(h.gate.request(req(store=False)).status, "sent")
        self.assertEqual(h.sink.data, {})

    def test_request_limit_per_window(self):
        h = Harness()
        self.assertEqual(h.gate.request(req(store=False)).status, "sent")
        self.assertEqual(h.gate.request(req(store=False)).status, "sent")
        self.assertEqual(h.gate.request(req(store=False)).reasons, ("request_limit_reached",))
        h.now += 61
        self.assertEqual(h.gate.request(req(store=False)).status, "sent")
        self.assertEqual(h.gate.outbound_calls, 3)

    def test_synthetic_rule_never_serves_production(self):
        h = Harness()
        self.assertEqual(h.gate.request(req(production=True)).reasons, ("synthetic_rule_in_production",))
        self.assertEqual(h.gate.outbound_calls, 0)

    def test_log_keeps_no_body_url_query_or_credentials(self):
        h = Harness()
        h.gate.request(req())
        h.gate.request(req(url=BASE + "/p?token=SECRET"))
        text = str(h.gate.log)
        for word in ("SECRET", "synthetic body", "token", "http"):
            self.assertNotIn(word, text)
        self.assertEqual(scrub_url("https://u:p@example.invalid/a/b?q=1#f"), "https://example.invalid/a/b")

    def test_revocation_cancels_queued_work(self):
        h = Harness()
        h.gate.enqueue(req(store=False))
        h.gate.enqueue(req(store=False))
        self.assertEqual(h.gate.cancel_source(U + "source:alpha"), 2)
        self.assertEqual(h.gate.run_queue(), [])
        self.assertEqual(h.gate.outbound_calls, 0)

    def test_decision_change_after_enqueue_denies_at_run_time(self):
        h = Harness()
        h.gate.enqueue(req(store=False))
        h.allow.clear()
        self.assertEqual([o.status for o in h.gate.run_queue()], ["denied"])
        self.assertEqual(h.gate.outbound_calls, 0)

    def test_expired_evidence_is_purged(self):
        h = Harness()
        h.gate.request(req())
        self.assertEqual(h.gate.purge_expired(), 0)
        h.now += 100
        self.assertEqual(h.gate.purge_expired(), 1)
        self.assertEqual(h.sink.data, {})

    def test_non_bytes_response_is_not_stored(self):
        h = Harness()
        h.gate._fetch = lambda url: "text"
        self.assertEqual(h.gate.request(req()).reasons, ("response_not_bytes",))
        self.assertEqual(h.sink.data, {})


    def test_dot_segments_in_path_are_out_of_scope(self):
        for tail in ("/../outside", "/a/../../outside", "/./page", "/%2e%2e/outside",
                     "/%2E%2E/outside", "/.%2e/outside", "/%252e%252e/outside",
                     "/a%2f..%2f..%2foutside", "/..",
                     "/alpha/..\\..\\outside", "/..\\outside", "/a\\b",
                     "/a%5c..%5c..%5coutside", "/a%5C..", "/a%255c..%255coutside"):
            h = Harness()
            self.assertEqual(h.gate.request(req(url=BASE + tail)).reasons,
                             ("url_out_of_scope",), tail)
            self.assertEqual((h.fetched, h.gate.outbound_calls), ([], 0), tail)
        h = Harness()
        self.assertEqual(h.gate.request(req(url=BASE + "/a..b/.c")).status, "sent")

    def test_fetch_error_fails_closed_with_fixed_code(self):
        def boom(_):
            raise OSError("secret network detail")
        h = Harness()
        h.gate._fetch = boom
        out = h.gate.request(req())
        self.assertEqual((out.status, out.reasons, out.evidence),
                         ("denied", ("fetch_failed",), None))
        self.assertEqual((h.gate.outbound_calls, h.sink.data), (1, {}))
        self.assertNotIn("secret", str(h.gate.log))
        self.assertEqual(h.gate.log[-1]["code"], "denied:fetch_failed")
        # The attempt may have reached the source, so it still counts against the limit.
        h.gate._fetch = h.fetch
        self.assertEqual(h.gate.request(req(store=False)).status, "sent")
        self.assertEqual(h.gate.request(req(store=False)).reasons, ("request_limit_reached",))

    def test_sink_error_fails_closed_and_returns_no_evidence(self):
        class BadSink(Sink):
            def put(self, key, body, meta):
                self.data[key] = (body, meta)
                raise OSError("secret storage detail")
        h = Harness()
        h.gate._sink = h.sink = BadSink()
        out = h.gate.request(req())
        self.assertEqual((out.status, out.reasons, out.evidence),
                         ("denied", ("store_failed",), None))
        self.assertEqual(h.sink.data, {})
        self.assertNotIn("secret", str(h.gate.log))
        self.assertEqual(h.gate.log[-1]["code"], "denied:store_failed")

    def test_non_boolean_allowed_fails_closed_and_sink_failure_keeps_prior_evidence(self):
        h = Harness()
        h.gate._decide = lambda _: Verdict("yes")
        out = h.gate.request(req())
        self.assertEqual((out.status, out.reasons, h.gate.outbound_calls),
                         ("denied", ("retrieve_not_permitted",), 0))

        rule_a = rule(max_requests=5)
        rule_b = rule(material_id=U + "material:other", attribution="Other", max_requests=5)
        h2 = Harness(rules=[rule_a, rule_b])
        first = h2.gate.request(req())
        self.assertEqual(first.status, "sent")
        second = h2.gate.request(req(material_id=U + "material:other"))
        self.assertEqual(second.status, "sent")
        self.assertNotEqual(first.evidence["key"], second.evidence["key"])
        self.assertEqual(len(h2.sink.data), 2)

        def fail_put(key, body, meta):
            h2.sink.data[key] = (body, meta)
            raise OSError("disk full")

        h2.sink.put = fail_put
        failed = h2.gate.request(req())
        self.assertEqual((failed.status, failed.reasons, failed.evidence),
                         ("denied", ("store_failed",), None))
        self.assertEqual(len(h2.sink.data), 2)
        self.assertIn(first.evidence["key"], h2.sink.data)

    def test_shared_sink_keeps_distinct_identities_across_gate_instances(self):
        shared_sink = Sink()
        decide = lambda _: Verdict(True)
        fetch = lambda _: b"synthetic body"

        gate1 = Gate([rule()], decide, fetch, shared_sink, lambda: 1000)
        out1 = gate1.request(req())
        self.assertEqual(out1.status, "sent")

        # Recreated / separate Gate instance with identical rule, clock, and content.
        gate2 = Gate([rule()], decide, fetch, shared_sink, lambda: 1000)
        out2 = gate2.request(req())
        self.assertEqual(out2.status, "sent")

        self.assertNotEqual(out1.evidence["key"], out2.evidence["key"])
        self.assertEqual(len(shared_sink.data), 2)
        self.assertIn(out1.evidence["key"], shared_sink.data)
        self.assertIn(out2.evidence["key"], shared_sink.data)
        self.assertEqual(shared_sink.data[out1.evidence["key"]][0], b"synthetic body")
        self.assertEqual(shared_sink.data[out2.evidence["key"]][0], b"synthetic body")

        class FailingSharedSink(Sink):
            def __init__(self, backing):
                self.data = backing.data

            def put(self, key, body, meta):
                self.data[key] = (body, meta)
                raise OSError("disk full")

        gate3 = Gate([rule()], decide, fetch, FailingSharedSink(shared_sink), lambda: 1000)
        failed = gate3.request(req())
        self.assertEqual((failed.status, failed.reasons, failed.evidence),
                         ("denied", ("store_failed",), None))
        self.assertEqual(len(shared_sink.data), 2)
        self.assertIn(out1.evidence["key"], shared_sink.data)
        self.assertIn(out2.evidence["key"], shared_sink.data)

    def test_short_window_rule_preserves_long_window_history_on_same_source(self):
        long_rule = rule(material_id=U + "material:long", max_requests=2, window_seconds=3600)
        short_rule = rule(material_id=U + "material:short", max_requests=10, window_seconds=60)
        h = Harness(rules=[long_rule, short_rule], now=1000)

        self.assertEqual(h.gate.request(req(material_id=U + "material:long", store=False)).status, "sent")
        h.now = 1001
        self.assertEqual(h.gate.request(req(material_id=U + "material:long", store=False)).status, "sent")
        h.now = 1002
        self.assertEqual(
            h.gate.request(req(material_id=U + "material:long", store=False)).reasons,
            ("request_limit_reached",),
        )

        # Past the 60s short window, still inside the 3600s long window.
        h.now = 1065
        self.assertEqual(h.gate.request(req(material_id=U + "material:short", store=False)).status, "sent")

        # The short-window call must not wipe the long-window timestamps from t=1000..1001.
        h.now = 1066
        self.assertEqual(
            h.gate.request(req(material_id=U + "material:long", store=False)).reasons,
            ("request_limit_reached",),
        )
        # The short-window rule still tracks only its own 60s window.
        self.assertEqual(h.gate.request(req(material_id=U + "material:short", store=False)).status, "sent")
        self.assertEqual(h.gate.outbound_calls, 4)

        # Once all prior timestamps age out of the 3600s window, the long rule recovers.
        h.now = 4666
        self.assertEqual(h.gate.request(req(material_id=U + "material:long", store=False)).status, "sent")
        self.assertEqual(h.gate.request(req(material_id=U + "material:long", store=False)).status, "sent")
        self.assertEqual(
            h.gate.request(req(material_id=U + "material:long", store=False)).reasons,
            ("request_limit_reached",),
        )
        self.assertEqual(h.gate.outbound_calls, 6)

    def test_short_window_rule_does_not_reset_larger_long_window_budget(self):
        long_rule = rule(material_id=U + "material:long", max_requests=4, window_seconds=3600)
        short_rule = rule(material_id=U + "material:short", max_requests=2, window_seconds=60)
        h = Harness(rules=[long_rule, short_rule], now=1000)

        self.assertEqual(h.gate.request(req(material_id=U + "material:long", store=False)).status, "sent")
        h.now = 1001
        self.assertEqual(h.gate.request(req(material_id=U + "material:long", store=False)).status, "sent")
        h.now = 1002
        self.assertEqual(
            h.gate.request(req(material_id=U + "material:short", store=False)).reasons,
            ("request_limit_reached",),
        )

        # Past the 60s window: short rule gets a slot, bringing total calls in 3600s to 3.
        h.now = 1065
        self.assertEqual(h.gate.request(req(material_id=U + "material:short", store=False)).status, "sent")

        # Only 1 slot remains in the 4-per-3600s budget.
        h.now = 1066
        self.assertEqual(h.gate.request(req(material_id=U + "material:long", store=False)).status, "sent")
        h.now = 1067
        self.assertEqual(
            h.gate.request(req(material_id=U + "material:long", store=False)).reasons,
            ("request_limit_reached",),
        )
        self.assertEqual(h.gate.outbound_calls, 4)

    def test_short_window_fetch_failure_and_other_source_windows(self):
        long_rule = rule(material_id=U + "material:long", max_requests=2, window_seconds=3600)
        short_rule = rule(material_id=U + "material:short", max_requests=5, window_seconds=60)
        beta_base = "https://example.invalid/synthetic/beta"
        beta_rule = rule(
            source_id=U + "source:beta",
            material_id=U + "material:beta",
            url_prefixes=(beta_base,),
            max_requests=1,
            window_seconds=10,
        )
        h = Harness(rules=[long_rule, short_rule, beta_rule], now=1000)

        self.assertEqual(h.gate.request(req(material_id=U + "material:long", store=False)).status, "sent")
        h.now = 1001
        self.assertEqual(h.gate.request(req(material_id=U + "material:long", store=False)).status, "sent")

        def boom(_):
            raise OSError("network error")

        h.now = 1065
        h.gate._fetch = boom
        self.assertEqual(
            h.gate.request(req(material_id=U + "material:short", store=False)).reasons,
            ("fetch_failed",),
        )
        h.gate._fetch = h.fetch

        # Failed short-window attempt neither wipes earlier long-window timestamps nor frees a slot.
        h.now = 1066
        self.assertEqual(
            h.gate.request(req(material_id=U + "material:long", store=False)).reasons,
            ("request_limit_reached",),
        )

        # A distinct source keeps its own shorter 10s window independent of alpha's 3600s window.
        beta_req = req(
            source_id=U + "source:beta",
            material_id=U + "material:beta",
            url=beta_base + "/page",
            store=False,
        )
        self.assertEqual(h.gate.request(beta_req).status, "sent")
        self.assertEqual(h.gate.request(beta_req).reasons, ("request_limit_reached",))
        h.now = 1076
        self.assertEqual(h.gate.request(beta_req).status, "sent")

    def test_generator_rules_pruning_and_backward_clock_step(self):
        rules = (
            r for r in (
                rule(material_id=U + "material:long", max_requests=2, window_seconds=3600),
                rule(material_id=U + "material:short", max_requests=5, window_seconds=60),
            )
        )
        h = Harness(rules=rules, now=1000)

        self.assertEqual(h.gate.request(req(material_id=U + "material:long", store=False)).status, "sent")
        h.now = 1001
        self.assertEqual(h.gate.request(req(material_id=U + "material:long", store=False)).status, "sent")

        # Backward clock step fails closed: prior timestamps remain counted.
        h.now = 995
        self.assertEqual(
            h.gate.request(req(material_id=U + "material:long", store=False)).reasons,
            ("request_limit_reached",),
        )

        # Short-window request after 60s retains long-window timestamps.
        h.now = 1065
        self.assertEqual(h.gate.request(req(material_id=U + "material:short", store=False)).status, "sent")
        self.assertEqual(
            h.gate.request(req(material_id=U + "material:long", store=False)).reasons,
            ("request_limit_reached",),
        )

        # Past the max window (3600s after 1065), expired entries are pruned on send.
        h.now = 4665
        self.assertEqual(h.gate.request(req(material_id=U + "material:short", store=False)).status, "sent")
        self.assertEqual(h.gate._sent[U + "source:alpha"], [4665])


if __name__ == "__main__":
    unittest.main()
