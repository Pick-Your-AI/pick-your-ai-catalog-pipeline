"""Synthetic scale and overload checks for the offline prototypes.

All data is fictional and generated in memory. These tests assert declared
structural limits and bounded failure behavior, never wall-clock speed:
timing depends on hardware and is only printed for the performance envelope.
"""
import hashlib
import time
import unittest

from src import quarantine as q
from src.audit import chain

CHAIN = "urn:pya:synthetic:chain:load"
HEAD0 = chain.empty_head(CHAIN)


def findings(revision, failed=()):
    causes = {"schema": "malformed", "identity": "identity_ambiguous",
              "evidence": "evidence_insufficient", "rights": "rights_unknown",
              "policy": "policy_denied"}
    return tuple(q.GateFinding(
        g, "reject" if g in failed else "pass",
        f"urn:pya:synthetic:evaluation:{revision}:{g}",
        causes[g] if g in failed else None) for g in q.GATES)


def item(n, failed=()):
    return (f"urn:pya:synthetic:candidate:{n}", 1, (), findings(1, failed))


def grow_chain(count):
    entries, head = (), HEAD0
    for n in range(count):
        entries = chain.append(
            entries, chain_id=CHAIN, event=b'{"n":%d}' % n,
            affected_objects={"urn:pya:synthetic:object:a": b'{"a":1}'},
            expected_head=head, expected_count=n)
        head = entries[-1].digest
    return entries, head


class QuarantineLoadTest(unittest.TestCase):
    def test_full_batch_with_every_candidate_quarantined(self):
        batch = tuple(item(n, failed=q.GATES) for n in range(q.MAX_BATCH))
        start = time.perf_counter()
        results = q.evaluate_batch(batch)
        print(f"\nquarantine full batch {q.MAX_BATCH}: "
              f"{time.perf_counter() - start:.4f}s (informational)")
        self.assertEqual(len(results), q.MAX_BATCH)
        for _, history, error in results:
            self.assertIsNone(error)
            self.assertEqual(history[-1].state, "quarantined")
            self.assertEqual(len(history[-1].causes), len(q.GATES))

    def test_sparse_evidence_batch_keeps_each_diagnostic(self):
        batch = tuple(item(n, failed=("evidence",) if n % 2 else ())
                      for n in range(q.MAX_BATCH))
        results = q.evaluate_batch(batch)
        states = [h[-1].state for _, h, _ in results]
        self.assertEqual(states.count("quarantined"), q.MAX_BATCH // 2)
        self.assertEqual(states.count("needs_independent_review"), q.MAX_BATCH // 2)

    def test_oversized_batch_is_refused_without_partial_output(self):
        batch = tuple(item(n) for n in range(q.MAX_BATCH + 1))
        with self.assertRaises(q.QuarantineError):
            q.evaluate_batch(batch)

    def test_malformed_and_duplicate_entries_do_not_hide_others(self):
        batch = (item(1), ("bad",), item(1), item(2, failed=("rights",)))
        results = q.evaluate_batch(batch)
        self.assertEqual([r[2] for r in results],
                         [None, "malformed_batch_item",
                          "duplicate_candidate_id", None])

    def test_retries_stop_at_the_attempt_limit(self):
        candidate = "urn:pya:synthetic:candidate:retry"
        history = ()
        for revision in range(1, q.MAX_ATTEMPTS + 1):
            history = q.append_attempt(history, candidate_id=candidate,
                                       revision=revision,
                                       findings=findings(revision, ("rights",)))
        self.assertEqual(len(history), q.MAX_ATTEMPTS)
        with self.assertRaises(q.QuarantineError):
            q.append_attempt(history, candidate_id=candidate,
                             revision=q.MAX_ATTEMPTS + 1,
                             findings=findings(q.MAX_ATTEMPTS + 1, ("rights",)))
        self.assertEqual(len(history), q.MAX_ATTEMPTS)


class AuditChainLoadTest(unittest.TestCase):
    def test_chain_grows_to_the_event_limit_then_refuses(self):
        start = time.perf_counter()
        entries, head = grow_chain(chain.MAX_EVENTS)
        print(f"\naudit chain {chain.MAX_EVENTS} events: "
              f"{time.perf_counter() - start:.2f}s (informational)")
        self.assertEqual(chain.verify(entries, chain_id=CHAIN, expected_head=head,
                                      expected_count=chain.MAX_EVENTS), head)
        with self.assertRaises(chain.ChainError) as ctx:
            chain.append(entries, chain_id=CHAIN, event=b'{"n":0}',
                         affected_objects={"urn:pya:synthetic:object:a": b'{"a":1}'},
                         expected_head=head, expected_count=chain.MAX_EVENTS)
        self.assertEqual(str(ctx.exception), "Event count limit exceeded")
        self.assertEqual(len(entries), chain.MAX_EVENTS)
        self.assertEqual(chain.verify(entries, chain_id=CHAIN, expected_head=head,
                                      expected_count=chain.MAX_EVENTS), head)

    def test_large_values_hit_the_byte_limit_not_unbounded_memory(self):
        big = b'{"x":"' + b"x" * (chain.MAX_VALUE_BYTES - 8) + b'"}'
        objects = {f"urn:pya:synthetic:object:{n}": big
                   for n in range(chain.MAX_OBJECTS)}
        per_entry_bytes = len(b"{}") + sum(
            len(k.encode("utf-8")) + len(v) for k, v in objects.items())
        fit_count = chain.MAX_CHAIN_BYTES // per_entry_bytes
        self.assertGreaterEqual(fit_count, 1)
        self.assertLess(fit_count, chain.MAX_EVENTS)

        entries, head = (), HEAD0
        for n in range(fit_count):
            entries = chain.append(entries, chain_id=CHAIN, event=b"{}",
                                   affected_objects=objects,
                                   expected_head=head, expected_count=n)
            head = entries[-1].digest
        self.assertEqual(len(entries), fit_count)
        self.assertEqual(chain.verify(entries, chain_id=CHAIN, expected_head=head,
                                      expected_count=fit_count), head)

        prior_entries, prior_head = entries, head
        with self.assertRaises(chain.ChainError) as ctx:
            chain.append(entries, chain_id=CHAIN, event=b"{}",
                         affected_objects=objects,
                         expected_head=head, expected_count=fit_count)
        self.assertEqual(str(ctx.exception), "Chain content limit exceeded")
        self.assertEqual(entries, prior_entries)
        self.assertEqual(chain.verify(entries, chain_id=CHAIN, expected_head=prior_head,
                                      expected_count=fit_count), prior_head)
        total = sum(len(e.event) + sum(len(k) + len(v) for k, v in e.affected_objects)
                    for e in entries)
        self.assertLessEqual(total, chain.MAX_CHAIN_BYTES)

    def test_too_many_affected_objects_are_refused(self):
        objects = {f"urn:pya:synthetic:object:{n}": b"{}"
                   for n in range(chain.MAX_OBJECTS + 1)}
        with self.assertRaises(chain.ChainError):
            chain.append((), chain_id=CHAIN, event=b"{}", affected_objects=objects,
                         expected_head=HEAD0, expected_count=0)

    def test_truncated_snapshot_is_not_silently_accepted(self):
        entries, head = grow_chain(8)
        with self.assertRaises(chain.ChainError):
            chain.verify(entries[:-1], chain_id=CHAIN, expected_head=head,
                         expected_count=8)

    def test_json_node_limit_is_enforced(self):
        wide = b'{"a":[' + b",".join([b"0"] * (chain.MAX_NODES + 1)) + b"]}"
        with self.assertRaises(chain.ChainError):
            chain.append((), chain_id=CHAIN, event=wide,
                         affected_objects={"urn:pya:synthetic:object:a": b"{}"},
                         expected_head=HEAD0, expected_count=0)


if __name__ == "__main__":
    unittest.main()
