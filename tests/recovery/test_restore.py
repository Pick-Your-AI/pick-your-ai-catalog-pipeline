"""Synthetic offline tests of restore verification. All data is fictional."""
import hashlib
import unittest

from src.recovery import RecoveryError, ready_to_resume, verify_restore

A = "urn:pya:synthetic:artifact:a"
B = "urn:pya:synthetic:artifact:b"
DATA = {A: b"fictional bytes a", B: b"fictional bytes b"}


def manifest(refs_a=()):
    return {"entries": [
        {"id": A, "sha256": hashlib.sha256(DATA[A]).hexdigest(), "refs": list(refs_a)},
        {"id": B, "sha256": hashlib.sha256(DATA[B]).hexdigest(), "refs": [A]},
    ]}


class VerifyTests(unittest.TestCase):
    def test_clean_restore_has_no_problems(self):
        self.assertEqual(verify_restore(manifest(), dict(DATA), set()), [])

    def test_lost_and_corrupted_objects_are_reported(self):
        self.assertEqual(verify_restore(manifest(), {A: DATA[A]}, set()), ["missing_object"])
        self.assertEqual(verify_restore(manifest(), {A: DATA[A], B: b"tampered"}, set()),
                         ["hash_mismatch"])

    def test_dangling_and_unexpected_are_reported(self):
        m = manifest(refs_a=["urn:pya:synthetic:artifact:gone"])
        self.assertEqual(verify_restore(m, dict(DATA), set()), ["dangling_reference"])
        extra = dict(DATA, **{"urn:pya:synthetic:artifact:extra": b"x"})
        self.assertEqual(verify_restore(manifest(), extra, set()), ["unexpected_object"])

    def test_withdrawn_item_found_in_restore_is_reported(self):
        for collection in (set, frozenset, tuple, list):
            with self.subTest(collection=collection.__name__):
                self.assertEqual(verify_restore(manifest(), dict(DATA), collection([B])),
                                 ["withdrawn_item_restored"])

    def test_unexpected_withdrawn_item_reports_both_problems(self):
        extra = "urn:pya:synthetic:artifact:withdrawn-extra"
        restored = {**DATA, extra: b"fictional extra bytes"}
        problems = verify_restore(manifest(), restored, {extra})
        self.assertEqual(problems, ["unexpected_object", "withdrawn_item_restored"])
        self.assertFalse(ready_to_resume(problems, True, True))

    def test_withdrawn_reference_keeps_resume_gate_closed(self):
        complete = manifest()
        without_target = {"entries": [complete["entries"][1]]}
        for index, restored, expected in (
            (complete, dict(DATA), ["reference_to_withdrawn", "withdrawn_item_restored"]),
            (complete, {B: DATA[B]}, ["reference_to_withdrawn"]),
            (without_target, {B: DATA[B]}, ["dangling_reference"]),
        ):
            with self.subTest(expected=expected):
                problems = verify_restore(index, restored, {A})
                self.assertEqual(problems, expected)
                self.assertFalse(ready_to_resume(problems, True, True))

    def test_withdrawn_unreferenced_entry_withheld_allows_resume(self):
        independent = {"entries": [
            {"id": A, "sha256": hashlib.sha256(DATA[A]).hexdigest(), "refs": []},
            {"id": B, "sha256": hashlib.sha256(DATA[B]).hexdigest(), "refs": []},
        ]}
        problems = verify_restore(independent, {B: DATA[B]}, {A})
        self.assertEqual(problems, [])
        self.assertTrue(ready_to_resume(problems, True, True))

    def test_malformed_input_is_rejected_without_echo(self):
        bad = manifest()
        bad["entries"][0]["sha256"] = "SECRET-not-a-hash"
        for args in ((bad, DATA, set()), ({"entries": []}, DATA, set()),
                     (manifest(), {"real-name": b"x"}, set()), (manifest(), DATA, {"real-name"}),
                     (manifest(), {A: "text"}, set()),
                     ({"entries": [manifest()["entries"][0]] * 2}, DATA, set())):
            with self.assertRaises(RecoveryError) as ctx:
                verify_restore(*args)
            self.assertNotIn("SECRET", str(ctx.exception))
            self.assertIsNone(ctx.exception.__cause__)
            self.assertIsNone(ctx.exception.__context__)


class ResumeGateTests(unittest.TestCase):
    def test_all_three_conditions_are_needed(self):
        self.assertTrue(ready_to_resume([], True, True))
        self.assertFalse(ready_to_resume(["hash_mismatch"], True, True))
        self.assertFalse(ready_to_resume([], False, True))
        self.assertFalse(ready_to_resume([], True, False))

    def test_truthy_values_do_not_count(self):
        for rights, withdrawals in ((1, True), (True, "yes"), (None, True), (True, None)):
            self.assertFalse(ready_to_resume([], rights, withdrawals))
        self.assertFalse(ready_to_resume(None, True, True))


if __name__ == "__main__":
    unittest.main()
