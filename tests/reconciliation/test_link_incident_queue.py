"""Offline positive and negative tests for #194 incident grouping, replay, and recovery."""

import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.reconciliation.link_incident_queue import (  # noqa: E402
    INCIDENT_STATUSES,
    QUEUE_STATUSES,
    SCHEMA_VERSION,
    LinkIncidentError,
    LinkIncidentQueue,
)
from src.reconciliation.link_response import FixtureTransport, classify_link_response  # noqa: E402

SRC_A = "urn:pya:synthetic:source-a"
SRC_B = "urn:pya:synthetic:source-b"
MAT_A = "urn:pya:synthetic:material-a"
MAT_B = "urn:pya:synthetic:material-b"
REC_1 = "urn:pya:synthetic:record-1"
REC_2 = "urn:pya:synthetic:record-2"
REC_3 = "urn:pya:synthetic:record-3"
URL_A = "https://example.invalid/docs/spec"
URL_B = "https://example.invalid/docs/other"
SHA_1 = "a" * 64
SHA_2 = "b" * 64


def _cfg():
    return {
        "max_redirects": 2,
        "max_retries": 1,
        "max_retry_after_seconds": 60,
        "max_response_bytes": 100_000,
        "timeout_seconds": 10,
        "allow_get_fallback": True,
        "allowed_destinations": ["https://example.invalid/docs/"],
    }


def _ref(record_id, *, source_id=SRC_A, material_id=MAT_A, url=URL_A, rev="v1.0.0", observed_at="2026-12-01T00:00:00Z"):
    return {
        "source_id": source_id,
        "material_id": material_id,
        "record_id": record_id,
        "url": url,
        "source_revision": rev,
        "observed_at": observed_at,
    }


def _probe(obs_id, checked_at, url, script, *, enrollment="fixture_only", expected_sha256=None, previous_result=None):
    return classify_link_response(
        observation_id=obs_id,
        checked_at=checked_at,
        url=url,
        enrollment=enrollment,
        config=_cfg(),
        transport=FixtureTransport(script),
        expected_sha256=expected_sha256,
        previous_result=previous_result,
    )


class LinkIncidentQueueTests(unittest.TestCase):
    def test_shared_url_groups_into_one_incident_preserving_distinct_records(self):
        q = LinkIncidentQueue({"default_failure_threshold": 2})
        refs = [
            _ref(REC_1, url=f"{URL_A}#section-1", rev="v1.0.0", observed_at="2026-12-01T00:00:00Z"),
            _ref(REC_2, url=f"{URL_A}#section-2", rev="v1.1.0", observed_at="2026-12-02T00:00:00Z"),
        ]
        receipt = _probe("urn:pya:synthetic:obs-1", "2026-12-16T00:00:00Z", URL_A, {("HEAD", URL_A): [{"status": 404}]})
        out = q.ingest_observation(SRC_A, receipt, refs)

        self.assertEqual(out["schema_version"], SCHEMA_VERSION)
        self.assertIs(out["synthetic"], True)
        self.assertIs(out["publication_eligible"], False)
        self.assertIs(out["claim_confirmed"], False)
        self.assertIs(out["replayed"], False)
        self.assertEqual(out["incident"]["status"], "review_needed")
        self.assertEqual(len(out["incident"]["affected_records"]), 2)
        self.assertEqual(out["incident"]["affected_records"][0]["url"], f"{URL_A}#section-1")
        self.assertEqual(out["incident"]["affected_records"][1]["url"], f"{URL_A}#section-2")
        self.assertEqual(len(q.incidents()), 1)
        self.assertEqual(len(q.decision_queue()), 1)
        self.assertEqual(q.decision_queue()[0]["status"], "open_review")

    def test_replay_is_idempotent_and_conflicting_replay_fails_closed(self):
        q = LinkIncidentQueue({"default_failure_threshold": 2})
        refs = [_ref(REC_1)]
        receipt = _probe("urn:pya:synthetic:obs-1", "2026-12-16T00:00:00Z", URL_A, {("HEAD", URL_A): [{"status": 503}, {"status": 503}]})

        first = q.ingest_observation(SRC_A, receipt, refs)
        replay = q.ingest_observation(SRC_A, receipt, refs)

        self.assertIs(first["replayed"], False)
        self.assertIs(replay["replayed"], True)
        self.assertEqual(replay["incident"]["consecutive_failures"], 1)
        self.assertEqual(replay["incident"]["status"], "retrying")
        self.assertEqual(len(q.decision_queue()), 0)

        altered = copy.deepcopy(receipt)
        altered["checked_at"] = "2026-12-16T01:00:00Z"
        with self.assertRaises(LinkIncidentError):
            q.ingest_observation(SRC_A, altered, refs)

    def test_transient_threshold_escalation_and_recovery_lifecycle(self):
        q = LinkIncidentQueue({"default_failure_threshold": 3, "per_source_thresholds": {SRC_A: 2}})
        refs = [_ref(REC_1)]

        r1 = _probe("urn:pya:synthetic:obs-1", "2026-12-16T00:00:00Z", URL_A, {("HEAD", URL_A): [{"status": 503}, {"status": 503}]})
        out1 = q.ingest_observation(SRC_A, r1, refs)
        self.assertEqual(out1["incident"]["status"], "retrying")
        self.assertEqual(len(q.decision_queue()), 0)

        r2 = _probe("urn:pya:synthetic:obs-2", "2026-12-16T01:00:00Z", URL_A, {("HEAD", URL_A): [{"timeout": True}, {"timeout": True}]})
        out2 = q.ingest_observation(SRC_A, r2, refs)
        self.assertEqual(out2["incident"]["status"], "review_needed")
        self.assertEqual(out2["incident"]["consecutive_failures"], 2)
        self.assertEqual(len(q.decision_queue()), 1)
        self.assertEqual(q.decision_queue()[0]["status"], "open_review")

        r3 = _probe("urn:pya:synthetic:obs-3", "2026-12-16T02:00:00Z", URL_A, {("HEAD", URL_A): [{"status": 200, "sha256": SHA_1}]}, previous_result="timeout")
        out3 = q.ingest_observation(SRC_A, r3, refs)
        self.assertEqual(out3["incident"]["status"], "recovered")
        self.assertEqual(out3["incident"]["recovered_at"], "2026-12-16T02:00:00Z")
        self.assertEqual(out3["incident"]["consecutive_failures"], 0)
        self.assertEqual(out3["incident"]["observation_ids"], ["urn:pya:synthetic:obs-1", "urn:pya:synthetic:obs-2", "urn:pya:synthetic:obs-3"])
        self.assertEqual(q.decision_queue()[0]["status"], "resolved_recovered")
        self.assertIn(out3["incident"]["status"], INCIDENT_STATUSES)
        self.assertIn(q.decision_queue()[0]["status"], QUEUE_STATUSES)

    def test_changed_digest_keeps_review_needed_across_reachable_and_timeout_until_resolved(self):
        q = LinkIncidentQueue({"default_failure_threshold": 3})
        refs = [_ref(REC_1)]
        changed = _probe(
            "urn:pya:synthetic:obs-1",
            "2026-12-16T00:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"status": 200, "sha256": SHA_2}]},
            expected_sha256=SHA_1,
        )
        out1 = q.ingest_observation(SRC_A, changed, refs)
        self.assertIs(out1["claim_confirmed"], False)
        self.assertEqual(out1["incident"]["status"], "review_needed")
        self.assertIs(out1["incident"]["change_review_required"], True)
        self.assertEqual(out1["queue_entry"]["status"], "open_review")
        self.assertEqual(out1["queue_entry"]["reason"], "content_changed_review_required")

        plain_reachable = _probe(
            "urn:pya:synthetic:obs-2",
            "2026-12-16T01:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"status": 200, "sha256": SHA_2}]},
        )
        out2 = q.ingest_observation(SRC_A, plain_reachable, refs)
        self.assertEqual(out2["incident"]["status"], "review_needed")
        self.assertIs(out2["incident"]["change_review_required"], True)
        self.assertIsNone(out2["incident"]["recovered_at"])
        self.assertEqual(out2["queue_entry"]["status"], "open_review")
        self.assertEqual(out2["queue_entry"]["reason"], "content_changed_review_required")

        transient_timeout = _probe(
            "urn:pya:synthetic:obs-3",
            "2026-12-16T02:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"timeout": True}, {"timeout": True}]},
        )
        out3 = q.ingest_observation(SRC_A, transient_timeout, refs)
        self.assertEqual(out3["incident"]["status"], "review_needed")
        self.assertIs(out3["incident"]["change_review_required"], True)
        self.assertEqual(out3["incident"]["consecutive_failures"], 1)
        self.assertEqual(out3["queue_entry"]["status"], "open_review")
        self.assertEqual(out3["queue_entry"]["reason"], "content_changed_review_required")

        # Subsequent clean reachable resets consecutive_failures but still awaits explicit review.
        reachable_again = _probe(
            "urn:pya:synthetic:obs-4",
            "2026-12-16T03:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"status": 200, "sha256": SHA_2}]},
        )
        out4 = q.ingest_observation(SRC_A, reachable_again, refs)
        self.assertEqual(out4["incident"]["status"], "review_needed")
        self.assertEqual(out4["incident"]["consecutive_failures"], 0)
        self.assertIs(out4["incident"]["change_review_required"], True)

        with self.assertRaises(LinkIncidentError):
            q.resolve_change_review(SRC_A, reviewed_at="2026-12-16T02:30:00Z")

        resolved = q.resolve_change_review(SRC_A, reviewed_at="2026-12-16T04:00:00Z")
        self.assertEqual(resolved["incident"]["status"], "recovered")
        self.assertIs(resolved["incident"]["change_review_required"], False)
        self.assertEqual(resolved["incident"]["recovered_at"], "2026-12-16T04:00:00Z")
        self.assertEqual(resolved["queue_entry"]["status"], "resolved_recovered")
        self.assertEqual(resolved["queue_entry"]["reason"], "change_review_approved")

    def test_stale_out_of_order_observation_does_not_overwrite_newer_state(self):
        q = LinkIncidentQueue({"default_failure_threshold": 3})
        refs = [_ref(REC_1)]

        newer_failure = _probe(
            "urn:pya:synthetic:obs-jan5",
            "2026-01-05T00:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"status": 503}, {"status": 503}]},
        )
        out_fail = q.ingest_observation(SRC_A, newer_failure, refs)
        self.assertIs(out_fail["stale_ignored"], False)
        self.assertEqual(out_fail["incident"]["status"], "retrying")
        self.assertEqual(out_fail["incident"]["latest_checked_at"], "2026-01-05T00:00:00Z")

        older_success = _probe(
            "urn:pya:synthetic:obs-jan1",
            "2026-01-01T00:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"status": 200, "sha256": SHA_1}]},
        )
        out_stale = q.ingest_observation(SRC_A, older_success, refs)
        self.assertIs(out_stale["stale_ignored"], True)
        self.assertEqual(out_stale["incident"]["status"], "retrying")
        self.assertEqual(out_stale["incident"]["consecutive_failures"], 1)
        self.assertEqual(out_stale["incident"]["latest_checked_at"], "2026-01-05T00:00:00Z")
        self.assertIsNone(out_stale["incident"]["recovered_at"])
        self.assertIsNone(out_stale["incident"]["last_successful_at"])

        replay_stale = q.ingest_observation(SRC_A, older_success, refs)
        self.assertIs(replay_stale["replayed"], True)
        self.assertIs(replay_stale["stale_ignored"], True)

    def test_resolve_change_review_preserves_review_needed_for_non_retryable_failure(self):
        q = LinkIncidentQueue({"default_failure_threshold": 3})
        refs = [_ref(REC_1)]

        changed = _probe(
            "urn:pya:synthetic:obs-1",
            "2026-12-16T00:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"status": 200, "sha256": SHA_2}]},
            expected_sha256=SHA_1,
        )
        q.ingest_observation(SRC_A, changed, refs)

        denied = _probe(
            "urn:pya:synthetic:obs-2",
            "2026-12-16T01:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"status": 403}]},
        )
        q.ingest_observation(SRC_A, denied, refs)

        resolved = q.resolve_change_review(SRC_A, reviewed_at="2026-12-16T02:00:00Z")
        self.assertEqual(resolved["incident"]["status"], "review_needed")
        self.assertIs(resolved["incident"]["change_review_required"], False)
        self.assertEqual(resolved["incident"]["consecutive_failures"], 1)
        self.assertEqual(resolved["queue_entry"]["status"], "open_review")
        self.assertEqual(resolved["queue_entry"]["reason"], "access_denied")

        summary = q.run_batch(
            "urn:pya:synthetic:batch-denied",
            [{"source_id": SRC_A, "eligible": False, "references": refs}],
            probe_fn=lambda _: {},
        )
        self.assertEqual(summary["counts"]["review_needed"], 1)

    def test_resolve_change_review_clears_queue_entry_for_retryable_failure_below_threshold(self):
        q = LinkIncidentQueue({"default_failure_threshold": 3})
        refs = [_ref(REC_1)]

        changed = _probe(
            "urn:pya:synthetic:obs-1",
            "2026-12-16T00:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"status": 200, "sha256": SHA_2}]},
            expected_sha256=SHA_1,
        )
        q.ingest_observation(SRC_A, changed, refs)

        timeout = _probe(
            "urn:pya:synthetic:obs-2",
            "2026-12-16T01:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"timeout": True}, {"timeout": True}]},
        )
        q.ingest_observation(SRC_A, timeout, refs)

        resolved = q.resolve_change_review(SRC_A, reviewed_at="2026-12-16T02:00:00Z")
        self.assertEqual(resolved["incident"]["status"], "retrying")
        self.assertIs(resolved["incident"]["change_review_required"], False)
        self.assertIsNone(resolved["queue_entry"])
        self.assertEqual(q.decision_queue(), [])

    def test_late_content_change_observation_opens_review_without_overwriting_newer_state(self):
        q = LinkIncidentQueue({"default_failure_threshold": 3})
        refs = [_ref(REC_1)]

        newer_timeout = _probe(
            "urn:pya:synthetic:obs-jan5",
            "2026-01-05T00:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"timeout": True}, {"timeout": True}]},
        )
        out_newer = q.ingest_observation(SRC_A, newer_timeout, refs)
        self.assertEqual(out_newer["incident"]["status"], "retrying")
        self.assertEqual(out_newer["incident"]["consecutive_failures"], 1)

        older_change = _probe(
            "urn:pya:synthetic:obs-jan2",
            "2026-01-02T00:00:00Z",
            URL_A,
            {("HEAD", URL_A): [{"status": 200, "sha256": SHA_2}]},
            expected_sha256=SHA_1,
        )
        out_late = q.ingest_observation(SRC_A, older_change, refs)
        self.assertIs(out_late["stale_ignored"], True)
        self.assertEqual(out_late["incident"]["status"], "review_needed")
        self.assertIs(out_late["incident"]["change_review_required"], True)
        self.assertEqual(out_late["incident"]["latest_checked_at"], "2026-01-05T00:00:00Z")
        self.assertEqual(out_late["incident"]["consecutive_failures"], 1)
        self.assertEqual(out_late["incident"]["latest_result"], "timeout")
        self.assertIsNone(out_late["incident"]["recovered_at"])
        self.assertEqual(out_late["queue_entry"]["status"], "open_review")
        self.assertEqual(out_late["queue_entry"]["reason"], "content_changed_review_required")

    def test_batch_checkpoint_resume_preserves_prior_complete_summary(self):
        q = LinkIncidentQueue({"default_failure_threshold": 2})
        targets = [
            {"source_id": SRC_A, "eligible": True, "references": [_ref(REC_1)]},
            {"source_id": SRC_B, "eligible": True, "references": [_ref(REC_3, source_id=SRC_B, material_id=MAT_B, url=URL_B)]},
        ]
        probed = []

        def probe_ok(target):
            probed.append(target["source_id"])
            url = URL_A if target["source_id"] == SRC_A else URL_B
            return _probe(f"urn:pya:synthetic:b1-{len(probed)}", "2026-12-16T00:00:00Z", url, {("HEAD", url): [{"status": 200}]})

        complete1 = q.run_batch("urn:pya:synthetic:batch-1", targets, probe_fn=probe_ok)
        self.assertIs(complete1["batch_complete"], True)
        self.assertIs(complete1["full_coverage_claimed"], True)
        self.assertEqual(complete1["counts"]["checked_in_run"], 2)

        probed.clear()
        partial = q.run_batch("urn:pya:synthetic:batch-2", targets, probe_fn=probe_ok, max_probes=1)
        self.assertIs(partial["batch_complete"], False)
        self.assertIs(partial["full_coverage_claimed"], False)
        self.assertEqual(partial["counts"]["checked_in_run"], 1)
        self.assertEqual(partial["counts"]["remaining"], 1)
        self.assertEqual(partial["active_complete_summary"]["batch_id"], "urn:pya:synthetic:batch-1")

        resumed = q.run_batch("urn:pya:synthetic:batch-2", targets, probe_fn=probe_ok)
        self.assertIs(resumed["batch_complete"], True)
        self.assertEqual(resumed["counts"]["skipped_checkpoint"], 1)
        self.assertEqual(resumed["counts"]["checked_in_run"], 1)
        self.assertEqual(probed, [SRC_A, SRC_B])
        self.assertEqual(resumed["active_complete_summary"]["batch_id"], "urn:pya:synthetic:batch-2")

    def test_negative_inputs_fail_closed_and_do_not_mutate_caller_data(self):
        q = LinkIncidentQueue({"default_failure_threshold": 2})
        refs = [_ref(REC_1)]
        refs_copy = copy.deepcopy(refs)
        receipt = _probe("urn:pya:synthetic:obs-1", "2026-12-16T00:00:00Z", URL_A, {("HEAD", URL_A): [{"status": 200}]})

        bad_synth = copy.deepcopy(receipt)
        bad_synth["synthetic"] = False
        with self.assertRaises(LinkIncidentError):
            q.ingest_observation(SRC_A, bad_synth, refs)

        bad_pub = copy.deepcopy(receipt)
        bad_pub["publication_eligible"] = True
        with self.assertRaises(LinkIncidentError):
            q.ingest_observation(SRC_A, bad_pub, refs)

        bad_query = [_ref(REC_1, url=f"{URL_A}?token=secret")]
        with self.assertRaises(LinkIncidentError):
            q.ingest_observation(SRC_A, receipt, bad_query)

        with self.assertRaises(LinkIncidentError):
            LinkIncidentQueue({"default_failure_threshold": True})

        with self.assertRaises(LinkIncidentError):
            LinkIncidentQueue({"default_failure_threshold": 0})

        self.assertEqual(refs, refs_copy)


if __name__ == "__main__":
    unittest.main()
