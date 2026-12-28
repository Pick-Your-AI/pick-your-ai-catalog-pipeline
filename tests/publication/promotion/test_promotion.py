"""Tests for the synthetic CP-10.02 atomic promotion draft.

The signature gate here is a toy: a signature is the manifest digest with a
fixed prefix. It stands in for a real verifier only so the order of steps can
be tested. It is not cryptography and does not model any custody choice.
"""
import copy
import hashlib
import json
import threading
import unittest

from src.publication.promote import (
    Gates, MANIFEST_VERSION, PACKET_VERSION, PromotionError, StoreError,
    SyntheticMemoryStore, promote, read_current)

CHANNEL = "urn:pya:synthetic:channel:pilot"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def toy_sign(manifest):
    return b"toy-sig:" + sha(manifest).encode()


def toy_verify(manifest, signature):
    return signature == toy_sign(manifest)


def gates(**over):
    base = dict(verify_signature=toy_verify,
                approvers_authorized=lambda approvers, channel: True,
                rights_active=lambda refs, channel: True)
    base.update(over)
    return Gates(**base)


def candidate(name, sequence, expected=None, bodies=None):
    cid = "urn:pya:synthetic:candidate:" + name
    bodies = bodies or {"catalog.json": b'{"records":[]}\n', "index.json": ("[" + name + "]").encode()}
    manifest = json.dumps({
        "schema_version": MANIFEST_VERSION, "synthetic": True, "candidate_id": cid,
        "objects": [{"name": n, "sha256": sha(b), "bytes": len(b)} for n, b in sorted(bodies.items())],
    }, sort_keys=True).encode()
    packet = {
        "schema_version": PACKET_VERSION, "synthetic": True, "candidate_id": cid,
        "manifest_sha256": sha(manifest), "channel": CHANNEL,
        "requested_by": "urn:pya:synthetic:person:requester",
        "approvers": ["urn:pya:synthetic:person:approver"],
        "rights_decision_refs": ["urn:pya:synthetic:rights:one"],
        "expected_current": expected, "sequence": sequence,
    }
    return packet, manifest, toy_sign(manifest), bodies


def run(store, parts, g=None):
    packet, manifest, signature, bodies = parts
    return promote(store, packet, manifest, signature, bodies, g or gates())


class FailingStore(SyntheticMemoryStore):
    def __init__(self, fail_on_put):
        super().__init__()
        self.fail_on_put, self.puts = fail_on_put, 0

    def put_object(self, digest, body):
        self.puts += 1
        if self.puts == self.fail_on_put:
            raise StoreError("interrupted")
        super().put_object(digest, body)


class PromoteTests(unittest.TestCase):
    def test_first_and_second_promotion(self):
        store = SyntheticMemoryStore()
        self.assertEqual(run(store, candidate("one", 1))["outcome"], "promoted")
        self.assertEqual(store.current(CHANNEL)["candidate_id"], "urn:pya:synthetic:candidate:one")
        second = candidate("two", 2, expected={"candidate_id": "urn:pya:synthetic:candidate:one", "sequence": 1})
        self.assertEqual(run(store, second)["outcome"], "promoted")
        view = read_current(store, CHANNEL, toy_verify)
        self.assertEqual(view["candidate_id"], "urn:pya:synthetic:candidate:two")

    def test_promotion_keeps_captured_inputs_across_gates(self):
        store = SyntheticMemoryStore()
        packet, manifest, signature, bodies = candidate("one", 1)
        expected_candidate = packet["candidate_id"]
        expected_approvers = tuple(packet["approvers"])
        expected_rights = tuple(packet["rights_decision_refs"])
        expected_bodies = bodies.copy()

        def verify_and_release_fixture_inputs(manifest_bytes, signature_bytes):
            packet["approvers"].clear()
            packet["rights_decision_refs"].clear()
            packet.clear()
            bodies.clear()
            return toy_verify(manifest_bytes, signature_bytes)

        fixture_gates = gates(
            verify_signature=verify_and_release_fixture_inputs,
            approvers_authorized=lambda approvers, channel: approvers == expected_approvers,
            rights_active=lambda refs, channel: refs == expected_rights,
        )
        result = promote(store, packet, manifest, signature, bodies, fixture_gates)

        self.assertEqual(result["outcome"], "promoted")
        self.assertEqual(read_current(store, CHANNEL, toy_verify), {
            "candidate_id": expected_candidate, "sequence": 1,
            "manifest": manifest, "objects": expected_bodies,
        })

    def test_gates_are_required_and_fail_closed(self):
        store = SyntheticMemoryStore()
        parts = candidate("one", 1)
        packet, manifest, signature, bodies = parts
        with self.assertRaises(PromotionError):
            promote(store, packet, manifest, signature, bodies, None)
        with self.assertRaises(TypeError):
            Gates(verify_signature=toy_verify)
        for name, gate, reason in (
                ("verify_signature", lambda m, s: 1, "signature_not_verified"),
                ("verify_signature", lambda m, s: 1 / 0, "signature_not_verified"),
                ("approvers_authorized", lambda a, c: "yes", "approvers_not_authorized"),
                ("rights_active", lambda r, c: None, "rights_not_active")):
            result = run(SyntheticMemoryStore(), parts, gates(**{name: gate}))
            self.assertEqual((result["outcome"], result["reason"]), ("refused", reason))

    def test_unsigned_or_wrongly_signed_never_becomes_current_or_uploaded(self):
        store = SyntheticMemoryStore()
        packet, manifest, _, bodies = candidate("one", 1)
        for signature in (b"", b"toy-sig:" + b"0" * 64):
            result = promote(store, packet, manifest, signature, bodies, gates())
            self.assertEqual(result["reason"], "signature_not_verified")
        self.assertIsNone(store.current(CHANNEL))
        self.assertFalse(store.has_object(sha(bodies["catalog.json"])))

    def test_hash_and_object_mismatches_refuse(self):
        store = SyntheticMemoryStore()
        packet, manifest, signature, bodies = candidate("one", 1)
        bad = dict(packet, manifest_sha256="0" * 64)
        self.assertEqual(promote(store, bad, manifest, signature, bodies, gates())["reason"], "manifest_hash_mismatch")
        tampered = dict(bodies, **{"catalog.json": b"changed"})
        self.assertEqual(promote(store, packet, manifest, signature, tampered, gates())["reason"], "object_hash_mismatch")
        extra = dict(bodies, extra=b"x")
        self.assertEqual(promote(store, packet, manifest, signature, extra, gates())["reason"], "object_set_mismatch")
        self.assertIsNone(store.current(CHANNEL))

    def test_interrupted_upload_keeps_prior_release(self):
        store = FailingStore(fail_on_put=0)
        run(store, candidate("one", 1))
        prior = store.current(CHANNEL)
        for fail_at in range(1, 5):  # two objects, manifest, signature
            store.fail_on_put, store.puts = fail_at, 0
            second = candidate("two", 2, expected={"candidate_id": prior["candidate_id"], "sequence": 1})
            result = run(store, second)
            self.assertEqual((result["outcome"], result["reason"]), ("refused", "upload_failed"), fail_at)
            self.assertEqual(store.current(CHANNEL), prior)
        self.assertEqual(read_current(store, CHANNEL, toy_verify)["candidate_id"], prior["candidate_id"])

    def test_stale_pointer_and_obsolete_sequence(self):
        store = SyntheticMemoryStore()
        run(store, candidate("one", 1))
        stale = candidate("two", 2, expected=None)
        self.assertEqual(run(store, stale)["reason"], "stale_pointer")
        wrong = candidate("two", 2, expected={"candidate_id": "urn:pya:synthetic:candidate:zzz", "sequence": 1})
        self.assertEqual(run(store, wrong)["reason"], "stale_pointer")
        old = candidate("old", 1, expected={"candidate_id": "urn:pya:synthetic:candidate:one", "sequence": 1})
        self.assertEqual(run(store, old)["reason"], "obsolete_sequence")

    def test_retry_is_idempotent_and_cannot_republish_obsolete(self):
        store = SyntheticMemoryStore()
        one = candidate("one", 1)
        run(store, one)
        self.assertEqual(run(store, one)["outcome"], "already_current")
        two = candidate("two", 2, expected={"candidate_id": "urn:pya:synthetic:candidate:one", "sequence": 1})
        run(store, two)
        self.assertEqual(run(store, two)["outcome"], "already_current")
        retry = run(store, one)
        self.assertEqual((retry["outcome"], retry["reason"]), ("refused", "obsolete_sequence"))
        self.assertEqual(store.current(CHANNEL)["candidate_id"], "urn:pya:synthetic:candidate:two")

    def test_already_current_retry_verifies_manifest_signature_objects_sequence_and_gates(self):
        store = FailingStore(fail_on_put=0)
        one = candidate("one", 1)
        self.assertEqual(run(store, one)["outcome"], "promoted")
        prior = store.current(CHANNEL)

        # A legitimate identical retry succeeds without writing to the store.
        store.fail_on_put, store.puts = 1, 0
        self.assertEqual(run(store, one), {
            "outcome": "already_current", "reason": None, "channel": CHANNEL,
            "candidate_id": one[0]["candidate_id"], "synthetic": True,
        })
        self.assertEqual(store.puts, 0)
        store.fail_on_put = 0

        packet, manifest, signature, bodies = one
        tampered_manifest = json.dumps({
            "schema_version": MANIFEST_VERSION, "synthetic": True,
            "candidate_id": packet["candidate_id"],
            "objects": [{"name": "evil.json", "sha256": "0" * 64, "bytes": 1}],
        }, sort_keys=True).encode()
        same_len_corrupt = dict(bodies, **{"catalog.json": b"X" * len(bodies["catalog.json"])})
        diff_len_corrupt = dict(bodies, **{"catalog.json": b"changed"})
        missing_object = {"catalog.json": bodies["catalog.json"]}
        extra_object = dict(bodies, **{"extra.json": b"x"})

        refusals = (
            ("tampered_manifest", packet, tampered_manifest, signature, bodies, gates(), "manifest_hash_mismatch"),
            ("empty_signature", packet, manifest, b"", bodies, gates(), "signature_not_verified"),
            ("bad_signature", packet, manifest, b"toy-sig:" + b"0" * 64, bodies, gates(), "signature_not_verified"),
            ("verify_gate_false", packet, manifest, signature, bodies,
             gates(verify_signature=lambda m, s: False), "signature_not_verified"),
            ("empty_objects", packet, manifest, signature, {}, gates(), "object_set_mismatch"),
            ("missing_object", packet, manifest, signature, missing_object, gates(), "object_set_mismatch"),
            ("extra_object", packet, manifest, signature, extra_object, gates(), "object_set_mismatch"),
            ("corrupt_same_len", packet, manifest, signature, same_len_corrupt, gates(), "object_hash_mismatch"),
            ("corrupt_diff_len", packet, manifest, signature, diff_len_corrupt, gates(), "object_hash_mismatch"),
            ("approvers_refused", packet, manifest, signature, bodies,
             gates(approvers_authorized=lambda a, c: False), "approvers_not_authorized"),
            ("rights_refused", packet, manifest, signature, bodies,
             gates(rights_active=lambda r, c: False), "rights_not_active"),
            ("higher_sequence", dict(packet, sequence=99), manifest, signature, bodies, gates(), "stale_pointer"),
            ("impossible_expected_seq",
             dict(packet, expected_current={"candidate_id": "urn:pya:synthetic:candidate:wrong", "sequence": 42}),
             manifest, signature, bodies, gates(), "obsolete_sequence"),
            ("equal_expected_seq",
             dict(packet, expected_current={"candidate_id": packet["candidate_id"], "sequence": 1}),
             manifest, signature, bodies, gates(), "obsolete_sequence"),
            ("combined_forgery",
             dict(packet, sequence=99,
                  expected_current={"candidate_id": "urn:pya:synthetic:candidate:wrong", "sequence": 42}),
             tampered_manifest, b"", {},
             Gates(lambda m, s: False, lambda a, c: False, lambda r, c: False), "stale_pointer"),
        )
        for label, pkt, man, sig, objs, g, expected_reason in refusals:
            with self.subTest(case=label):
                result = promote(store, pkt, man, sig, objs, g)
                self.assertEqual((result["outcome"], result["reason"]), ("refused", expected_reason))
                self.assertEqual(store.current(CHANNEL), prior)

        # Lower sequence for the same current candidate is refused as obsolete_sequence.
        store_seq2 = SyntheticMemoryStore()
        at_seq2 = candidate("one", 2)
        self.assertEqual(run(store_seq2, at_seq2)["outcome"], "promoted")
        self.assertEqual(run(store_seq2, at_seq2)["outcome"], "already_current")
        lower_seq = (dict(at_seq2[0], sequence=1), at_seq2[1], at_seq2[2], at_seq2[3])
        result = run(store_seq2, lower_seq)
        self.assertEqual((result["outcome"], result["reason"]), ("refused", "obsolete_sequence"))

    def test_retry_refuses_when_revoked_or_superseded_during_gate(self):
        store = SyntheticMemoryStore()
        one = candidate("one", 1)
        self.assertEqual(run(store, one)["outcome"], "promoted")

        # Revoked after promotion cannot return already_current.
        revoked_store = SyntheticMemoryStore()
        self.assertEqual(run(revoked_store, one)["outcome"], "promoted")
        revoked_store.mark_revoked(one[0]["candidate_id"])
        self.assertEqual(
            (run(revoked_store, one)["outcome"], run(revoked_store, one)["reason"]),
            ("refused", "candidate_revoked"),
        )

        # Revoked while verifying a retry cannot return already_current.
        mid_revoke_store = SyntheticMemoryStore()
        self.assertEqual(run(mid_revoke_store, one)["outcome"], "promoted")

        def verify_and_revoke(manifest_bytes, signature_bytes):
            mid_revoke_store.mark_revoked(one[0]["candidate_id"])
            return toy_verify(manifest_bytes, signature_bytes)

        result = run(mid_revoke_store, one, gates(verify_signature=verify_and_revoke))
        self.assertEqual((result["outcome"], result["reason"]), ("refused", "candidate_revoked"))

        # Superseded by a newer release while verifying a retry refuses as obsolete_sequence.
        two = candidate("two", 2, expected={"candidate_id": one[0]["candidate_id"], "sequence": 1})

        def verify_and_supersede(manifest_bytes, signature_bytes):
            self.assertEqual(run(store, two)["outcome"], "promoted")
            return toy_verify(manifest_bytes, signature_bytes)

        result = run(store, one, gates(verify_signature=verify_and_supersede))
        self.assertEqual((result["outcome"], result["reason"]), ("refused", "obsolete_sequence"))
        self.assertEqual(read_current(store, CHANNEL, toy_verify)["candidate_id"], two[0]["candidate_id"])

    def test_revoked_candidate_cannot_be_promoted_or_retried(self):
        store = SyntheticMemoryStore()
        parts = candidate("one", 1)
        store.mark_revoked(parts[0]["candidate_id"])
        self.assertEqual(run(store, parts)["reason"], "candidate_revoked")
        self.assertIsNone(store.current(CHANNEL))

    def test_revocation_during_upload_preserves_prior_release(self):
        class RevokeDuringUploadStore(SyntheticMemoryStore):
            def __init__(self, target_candidate):
                super().__init__()
                self.target_candidate = target_candidate
                self.revoked_mid_upload = False

            def put_object(self, digest, body):
                super().put_object(digest, body)
                if not self.revoked_mid_upload:
                    self.revoked_mid_upload = True
                    self.mark_revoked(self.target_candidate)

        one = candidate("one", 1)
        two = candidate("two", 2, expected={"candidate_id": one[0]["candidate_id"], "sequence": 1})
        store = RevokeDuringUploadStore(two[0]["candidate_id"])
        store.revoked_mid_upload = True  # allow candidate one upload
        self.assertEqual(run(store, one)["outcome"], "promoted")
        store.revoked_mid_upload = False
        result = run(store, two)
        self.assertEqual((result["outcome"], result["reason"]), ("refused", "candidate_revoked"))
        self.assertEqual(read_current(store, CHANNEL, toy_verify)["candidate_id"], one[0]["candidate_id"])

    def test_rights_and_approvers_are_checked_at_promotion_time(self):
        seen = []
        store = SyntheticMemoryStore()
        parts = candidate("one", 1)
        run(store, parts, gates(rights_active=lambda refs, ch: seen.append((refs, ch)) or False))
        self.assertEqual(seen, [(("urn:pya:synthetic:rights:one",), CHANNEL)])
        self.assertIsNone(store.current(CHANNEL))

    def test_malformed_packets_raise(self):
        packet, manifest, signature, bodies = candidate("one", 1)
        store = SyntheticMemoryStore()
        variants = []
        for key, value in (("synthetic", False), ("sequence", 0), ("sequence", True), ("channel", "x"),
                           ("approvers", []), ("approvers", ["urn:pya:synthetic:person:requester"]),
                           ("manifest_sha256", "ABC"), ("expected_current", {"candidate_id": "x"})):
            variants.append(dict(packet, **{key: value}))
        variants.append(dict(packet, extra=1))
        for bad in variants:
            with self.assertRaises(PromotionError):
                promote(store, bad, manifest, signature, bodies, gates())
        with self.assertRaises(PromotionError):
            promote(store, packet, b"not json", signature, bodies, gates())
        with self.assertRaises(PromotionError):
            promote(store, packet, manifest, "sig", bodies, gates())

    def test_concurrent_promotions_allow_exactly_one_winner(self):
        store = SyntheticMemoryStore()
        run(store, candidate("base", 1))
        base = {"candidate_id": "urn:pya:synthetic:candidate:base", "sequence": 1}
        contenders = [candidate("c%d" % i, 2, expected=base) for i in range(12)]
        results, barrier = [], threading.Barrier(len(contenders))

        def worker(parts):
            barrier.wait()
            results.append(run(store, parts))

        threads = [threading.Thread(target=worker, args=(p,)) for p in contenders]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(sorted(r["outcome"] for r in results).count("promoted"), 1)
        winner = [r["candidate_id"] for r in results if r["outcome"] == "promoted"][0]
        self.assertEqual(store.current(CHANNEL)["candidate_id"], winner)
        self.assertEqual(read_current(store, CHANNEL, toy_verify)["candidate_id"], winner)


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        self.store = SyntheticMemoryStore()
        self.parts = candidate("one", 1)
        run(self.store, self.parts)

    def test_no_release_means_no_data(self):
        with self.assertRaises(PromotionError):
            read_current(SyntheticMemoryStore(), CHANNEL, toy_verify)

    def test_unverifiable_signature_is_rejected(self):
        with self.assertRaises(PromotionError):
            read_current(self.store, CHANNEL, lambda m, s: False)

    def test_corrupted_object_is_rejected(self):
        digest = sha(self.parts[3]["catalog.json"])
        self.store._objects[digest] = b"corrupt"
        with self.assertRaises(PromotionError):
            read_current(self.store, CHANNEL, toy_verify)

    def test_missing_object_is_rejected(self):
        del self.store._objects[sha(self.parts[3]["index.json"])]
        with self.assertRaises(PromotionError):
            read_current(self.store, CHANNEL, toy_verify)

    def test_revoked_current_release_is_refused(self):
        self.assertEqual(read_current(self.store, CHANNEL, toy_verify)["candidate_id"],
                         self.parts[0]["candidate_id"])
        self.store.mark_revoked(self.parts[0]["candidate_id"])
        with self.assertRaises(PromotionError) as ctx:
            read_current(self.store, CHANNEL, toy_verify)
        self.assertEqual(str(ctx.exception), "current release is revoked")

    def test_swapped_manifest_is_rejected(self):
        other = candidate("other", 1)
        self.store._objects[self.store.current(CHANNEL)["manifest_sha256"]] = other[1]
        with self.assertRaises(PromotionError):
            read_current(self.store, CHANNEL, toy_verify)


if __name__ == "__main__":
    unittest.main()
