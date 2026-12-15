"""Offline tests for synthetic rights-change impact and stop-publication controls."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from src.policy.rights_change import (  # noqa: E402
    RightsChangeError, RightsLedger, affected, check_event, may_publish,
    plan_withdrawal, rollback_targets)

D1 = "urn:pya:synthetic:rights:fictional-lab:1"
D2 = "urn:pya:synthetic:rights:fictional-lab:2"


def event(n=1, kind="withdrawal", decision=D1, effective="2026-11-20T00:00:00Z"):
    return {
        "schema_version": "rights-change-event-draft-0.1.0", "synthetic": True,
        "event_id": f"urn:pya:synthetic:rights-event:{n}", "decision_id": decision,
        "change_kind": kind, "effective_at": effective, "recorded_at": "2026-11-21T00:00:00Z",
        "evidence_refs": ["urn:pya:synthetic:evidence:notice"], "operations": ["redistribute"]}


INVENTORY = {
    "observation": [{"id": "urn:pya:synthetic:observation:a", "decision_ids": [D1]}],
    "projection": [{"id": "urn:pya:synthetic:projection:a", "decision_ids": [D1, D2]},
                   {"id": "urn:pya:synthetic:projection:b", "decision_ids": [D2]}],
    "snapshot": [{"id": "urn:pya:synthetic:snapshot:1", "decision_ids": [D1], "released_at": "2026-11-01T00:00:00Z"},
                 {"id": "urn:pya:synthetic:snapshot:2", "decision_ids": [D2], "released_at": "2026-11-10T00:00:00Z"}],
    "channel": [{"id": "urn:pya:synthetic:channel:consumer-a", "decision_ids": [D1]}],
}


class RightsChangeTests(unittest.TestCase):
    def test_affected_found_by_decision_identity_and_minimal(self):
        hit = affected(D1, INVENTORY)
        self.assertEqual(hit["projection"], ["urn:pya:synthetic:projection:a"])
        self.assertEqual(hit["snapshot"], ["urn:pya:synthetic:snapshot:1"])
        self.assertEqual(hit["channel"], ["urn:pya:synthetic:channel:consumer-a"])
        self.assertEqual(affected("urn:pya:synthetic:rights:none", INVENTORY),
                         {k: [] for k in ("observation", "projection", "snapshot", "channel")})

    def test_plan_is_proposal_only(self):
        plan = plan_withdrawal(event(), INVENTORY)
        self.assertTrue(plan["quarantine_new_runs"])
        self.assertEqual(plan["invalidate_pointers"], ["urn:pya:synthetic:snapshot:1"])
        self.assertEqual(plan["notify_consumer_workflows"], ["urn:pya:synthetic:channel:consumer-a"])

    def test_replay_retry_and_rollback_blocked_after_effective_time(self):
        ledger = RightsLedger()
        ledger.record(event())
        snap1, snap2 = INVENTORY["snapshot"]
        self.assertTrue(may_publish(snap1, ledger, "2026-11-19T00:00:00Z"))  # before effect
        self.assertFalse(may_publish(snap1, ledger, "2026-11-20T00:00:00Z"))  # replay or retry
        self.assertTrue(may_publish(snap2, ledger, "2026-11-20T00:00:00Z"))
        self.assertEqual(rollback_targets(INVENTORY["snapshot"], ledger, "2026-12-01T00:00:00Z"),
                         ["urn:pya:synthetic:snapshot:2"])

    def test_all_change_kinds_stop_use_and_dispute_fails_closed(self):
        for kind in ("expiry", "withdrawal", "dispute", "corrected_interpretation"):
            ledger = RightsLedger()
            ledger.record(event(kind=kind))
            self.assertTrue(ledger.stopped(D1, "2026-11-20T00:00:00Z"), kind)

    def test_history_is_append_only_and_ordered_by_effective_time(self):
        ledger = RightsLedger()
        ledger.record(event(2, "dispute", effective="2026-11-21T00:00:00Z"))
        ledger.record(event(1, "expiry", effective="2026-11-20T00:00:00Z"))
        self.assertEqual([e["change_kind"] for e in ledger.history(D1)], ["expiry", "dispute"])
        with self.assertRaises(RightsChangeError):
            ledger.record(event(1))  # duplicate event id cannot rewrite history

    def test_item_without_decision_dependency_is_never_publishable(self):
        ledger = RightsLedger()
        for item in ({}, {"decision_ids": []}, {"decision_ids": "x"}, {"decision_ids": [1]}):
            self.assertFalse(may_publish(item, ledger, "2026-11-20T00:00:00Z"))

    def test_rejects_malformed_events_without_echoing_input(self):
        bad = [event(kind="restored"), {**event(), "synthetic": False},
               {**event(), "extra": 1}, {**event(), "decision_id": "urn:pya:real:x"},
               {**event(), "evidence_refs": []}, {**event(), "effective_at": "2026-11-30T00:00:00Z"},
               {**event(), "schema_version": "other"}, [], None]
        for item in bad:
            with self.assertRaises(RightsChangeError) as ctx:
                check_event(item)
            self.assertNotIn("restored", str(ctx.exception))

    def test_rejects_malformed_inventory(self):
        broken = deepcopy(INVENTORY)
        broken["snapshot"][0]["id"] = "not-a-urn"
        with self.assertRaises(RightsChangeError):
            affected(D1, broken)
        with self.assertRaises(RightsChangeError):
            affected(D1, [])
        for bad_kind in (None, "not-a-list", 123):
            bad_inv = deepcopy(INVENTORY)
            bad_inv["snapshot"] = bad_kind
            with self.assertRaises(RightsChangeError):
                affected(D1, bad_inv)
        bad_dec = deepcopy(INVENTORY)
        bad_dec["snapshot"][0]["decision_ids"] = ["not-a-urn"]
        with self.assertRaises(RightsChangeError):
            affected(D1, bad_dec)

    def test_rejects_invalid_timestamps_and_non_utc_offsets(self):
        ledger = RightsLedger()
        ledger.record(event(effective="2026-11-20T10:00:00Z"))
        snap = INVENTORY["snapshot"][0]
        for bad_at in ("", "2026-11-20", "2026-11-20T09:00:00-05:00", "2026-02-30T00:00:00Z", None):
            with self.subTest(bad_at=bad_at):
                with self.assertRaises(RightsChangeError):
                    ledger.stopped(D1, bad_at)
                with self.assertRaises(RightsChangeError):
                    ledger.stopped_decisions(bad_at)
                with self.assertRaises(RightsChangeError):
                    may_publish(snap, ledger, bad_at)
        with self.assertRaises(RightsChangeError):
            check_event(event(effective="2026-02-30T00:00:00Z"))

    def test_may_publish_fails_closed_on_non_mapping_and_non_urn_decisions(self):
        ledger = RightsLedger()
        for bad_item in (None, [], "x", {"decision_ids": [""]}, {"decision_ids": ["urn:pya:real:1"]}):
            self.assertFalse(may_publish(bad_item, ledger, "2026-11-20T00:00:00Z"))

    def test_ledger_record_and_history_are_immutable(self):
        ledger = RightsLedger()
        ev = event(effective="2026-11-20T00:00:00Z")
        ret = ledger.record(ev)
        ev["effective_at"] = "2099-01-01T00:00:00Z"
        ev["evidence_refs"].append("urn:pya:synthetic:evidence:caller")
        ret["change_kind"] = "expiry"
        ret["evidence_refs"].append("urn:pya:synthetic:evidence:returned")
        hist = ledger.history(D1)
        hist[0]["decision_id"] = D2
        self.assertEqual(ledger.history(D1)[0]["effective_at"], "2026-11-20T00:00:00Z")
        self.assertEqual(ledger.history(D1)[0]["change_kind"], "withdrawal")
        self.assertEqual(ledger.history(D1)[0]["evidence_refs"], ["urn:pya:synthetic:evidence:notice"])

    def test_rollback_targets_rejects_missing_released_at_or_id(self):
        ledger = RightsLedger()
        for bad_snap in (
            {"id": "urn:pya:synthetic:snapshot:1", "decision_ids": [D1]},
            {"decision_ids": [D1], "released_at": "2026-11-01T00:00:00Z"},
            {"id": "urn:pya:synthetic:snapshot:1", "decision_ids": [D1], "released_at": "2026-02-30T00:00:00Z"},
        ):
            with self.assertRaises(RightsChangeError):
                rollback_targets([bad_snap], ledger, "2026-11-20T00:00:00Z")

    def test_rollback_targets_rejects_duplicate_snapshot_ids(self):
        ledger = RightsLedger()
        dup = [
            {"id": "urn:pya:synthetic:snapshot:1", "decision_ids": [D2], "released_at": "2026-11-01T00:00:00Z"},
            {"id": "urn:pya:synthetic:snapshot:1", "decision_ids": [D2], "released_at": "2026-11-02T00:00:00Z"},
        ]
        with self.assertRaises(RightsChangeError) as ctx:
            rollback_targets(dup, ledger, "2026-11-20T00:00:00Z")
        self.assertEqual(str(ctx.exception), "duplicate snapshot id")

    def test_rollback_targets_excludes_future_snapshots_and_includes_boundary(self):
        ledger = RightsLedger()
        snapshots = [
            {"id": "urn:pya:synthetic:snapshot:past", "decision_ids": [D2], "released_at": "2026-11-10T00:00:00Z"},
            {"id": "urn:pya:synthetic:snapshot:boundary", "decision_ids": [D2], "released_at": "2026-11-20T00:00:00Z"},
            {"id": "urn:pya:synthetic:snapshot:future", "decision_ids": [D2], "released_at": "2026-11-20T00:00:01Z"},
        ]
        self.assertEqual(
            rollback_targets(snapshots, ledger, "2026-11-20T00:00:00Z"),
            ["urn:pya:synthetic:snapshot:boundary", "urn:pya:synthetic:snapshot:past"],
        )


if __name__ == "__main__":
    unittest.main()
