"""Synthetic-only delivery index and integrity tests (no IO or network)."""
import copy
import hashlib
import itertools
import unittest

from src.delivery import replay
from src.delivery.artifact_index import (IndexError_, check_single_manifest, etag,
                                         lookup, validate_index, verify_object, verify_ranges)

BODY = b'{"synthetic": true}'


def entry(revision="r1", body=BODY, manifest="synthetic:rm-1"):
    return {"artifact_id": "synthetic:catalog", "revision": revision, "release_manifest_id": manifest,
            "object_path": f"versions/{revision}/catalog.json", "sha256": hashlib.sha256(body).hexdigest(),
            "size_bytes": len(body), "media_type": "application/json",
            "attribution": ["synthetic:source-a"], "field_eligibility": "synthetic_not_a_rights_grant"}


def index(entries=None):
    return {"schema_version": "0.1-draft", "index_id": "synthetic:idx", "synthetic": True,
            "publication_eligible": False, "channels": ["authenticated_v1_handoff"],
            "current_pointer": "not_authorized", "public_mirror": "not_authorized",
            "entries": entries or [entry()]}


class DeliveryIndexTests(unittest.TestCase):
    def test_valid_object_and_etag(self):
        e = lookup(index(), "synthetic:catalog", "r1")
        r = verify_object(e, BODY)
        self.assertEqual(r["etag"], etag(e))
        self.assertFalse(r["delivery_authorized"] or r["publication_eligible"])

    def test_corrupt_or_truncated_object_denied(self):
        e = entry()
        for bad in (b'{"synthetic": false}', BODY[:-1], BODY + b" ", b""):
            with self.assertRaises(IndexError_):
                verify_object(e, bad)

    def test_ranges_must_be_complete_and_gap_free(self):
        e = entry()
        self.assertTrue(verify_ranges(e, [(5, BODY[5:]), (0, BODY[:5])])["verified"])
        for parts in ([(0, BODY[:5])], [(0, BODY[:5]), (6, BODY[6:])],
                      [(0, BODY[:5]), (4, BODY[4:])], [(0, BODY), (len(BODY), b"x")],
                      [()], [(0,)], [None], [("0", b"a"), (0, b"b")], [(True, BODY)],
                      [(0, "not-bytes")], None):
            with self.subTest(parts=parts):
                with self.assertRaises(IndexError_):
                    verify_ranges(e, parts)

    def test_retried_empty_part_is_accepted_in_any_order(self):
        # Two parts whose first attempt returned no bytes, next to their retries.
        for parts in itertools.permutations([(0, b""), (0, BODY[:5]), (5, b""), (5, BODY[5:])]):
            with self.subTest(parts=parts):
                self.assertTrue(verify_ranges(entry(), parts)["verified"])

    def test_unknown_and_withheld_versions_unavailable(self):
        with self.assertRaises(IndexError_):
            lookup(index(), "synthetic:catalog", "r9")
        with self.assertRaises(IndexError_):
            lookup(index(), "synthetic:catalog", "r1", frozenset({"synthetic:catalog@r1"}))

    def test_lookup_denies_identifiers_that_are_not_text(self):
        for artifact_id, revision in ((None, "r1"), ("synthetic:catalog", 1), (["synthetic:catalog"], ["r1"])):
            with self.subTest(artifact_id=artifact_id, revision=revision):
                with self.assertRaisesRegex(IndexError_, "^version unavailable$"):
                    lookup(index(), artifact_id, revision)

    def test_withdrawn_version_is_never_served_whatever_shape_is_passed(self):
        version = {"artifact_id": "synthetic:catalog", "revision": "r10"}
        feed = {"schema_version": "0.1-draft", "stream_id": "synthetic:feed", "synthetic": True,
                "publication_eligible": False, "events": [{
                    "event_id": "synthetic:ev-1", "sequence": 1, "kind": "mandatory_withdrawal",
                    "required_action": "withhold_and_purge", "affected_versions": [version],
                    "public_explanation": "This catalog version must be withdrawn."}]}
        withheld = replay(feed)["state"]["withheld_versions"]
        doc = index([entry("r1"), entry("r10")])
        for accepted in (withheld, tuple(withheld), set(withheld)):
            self.assertEqual(lookup(doc, "synthetic:catalog", "r1", accepted)["revision"], "r1")
            with self.assertRaisesRegex(IndexError_, "^version unavailable$"):
                lookup(doc, "synthetic:catalog", "r10", accepted)
        # The feed's own objects, pairs, an iterator that is already used up, one bare string, nothing.
        for shape in ([version], {("synthetic:catalog", "r10")}, iter([]), withheld[0], None):
            with self.subTest(shape=shape):
                with self.assertRaisesRegex(IndexError_, "^invalid withheld versions$"):
                    lookup(doc, "synthetic:catalog", "r10", shape)

    def test_pointer_and_mirror_stay_unauthorized(self):
        for key, value in (("current_pointer", "latest"), ("public_mirror", "enabled"),
                           ("publication_eligible", True), ("synthetic", False),
                           ("channels", ["public_mirror"])):
            doc = index()
            doc[key] = value
            with self.assertRaises(IndexError_):
                validate_index(doc)

    def test_bad_entries_rejected(self):
        for mutate in (lambda e: e.update(object_path="../etc/passwd"),
                       lambda e: e.update(object_path="versions/r1/a/b"),
                       lambda e: e.update(object_path="versions/r2/catalog.json"),
                       lambda e: e.update(sha256="A" * 64),
                       lambda e: e.update(size_bytes=-1),
                       lambda e: e.update(attribution=[]),
                       lambda e: e.update(field_eligibility="granted"),
                       lambda e: e.update(url="https://example.invalid/x"),
                       lambda e: e.pop("attribution")):
            e = copy.deepcopy(entry())
            mutate(e)
            with self.assertRaises(IndexError_):
                validate_index(index([e]))

    def test_duplicate_version_or_path_rejected(self):
        with self.assertRaises(IndexError_):
            validate_index(index([entry(), entry()]))

    def test_never_mix_release_manifests(self):
        self.assertEqual(check_single_manifest([entry("r1"), entry("r2")]), "synthetic:rm-1")
        with self.assertRaises(IndexError_):
            check_single_manifest([entry("r1"), entry("r2", manifest="synthetic:rm-2")])

    def test_errors_do_not_echo_input(self):
        doc = index()
        doc["entries"][0]["object_path"] = "SECRET-TOKEN"
        with self.assertRaises(IndexError_) as ctx:
            validate_index(doc)
        self.assertNotIn("SECRET", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
