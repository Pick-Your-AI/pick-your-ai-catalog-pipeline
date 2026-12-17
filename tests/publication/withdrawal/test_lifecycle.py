"""Tests for the synthetic CP-10.03 lifecycle, rollback and withdrawal draft."""
import hashlib
import unittest

from src.publication.lifecycle import (
    Gates, LifecycleError, ReleaseHistory, SERVING_PATHS, WithdrawalLedger,
    retention_for, servable_fields)

CH = "urn:pya:synthetic:channel:pilot"


def rid(n):
    return "urn:pya:synthetic:release:r%d" % n


def fid(n):
    return "urn:pya:synthetic:field:f%d" % n


def digest(n):
    return hashlib.sha256(b"payload-%d" % n).hexdigest()


def gates(bad_integrity=(), no_rights=()):
    return Gates(
        rights_eligible=lambda r, fields, ch: r not in no_rights,
        integrity_ok=lambda r, d: r not in bad_integrity and any(d == digest(n) for n in range(20)))


def build(count=3, fields=None):
    history, ledger = ReleaseHistory(), WithdrawalLedger()
    for n in range(1, count + 1):
        history.promote(rid(n), CH, n, digest(n), fields or [fid(1), fid(2), fid(n + 10)], ledger)
    return history, ledger


class StateTests(unittest.TestCase):
    def test_promotion_supersedes_prior(self):
        history, _ = build(2)
        self.assertEqual(history.release(rid(1))["state"], "superseded")
        self.assertEqual(history.current(CH), rid(2))

    def test_states_are_distinct_and_have_separate_retention(self):
        for state in ("superseded", "faulty", "withdrawn", "legally_restricted"):
            rule = retention_for(state)
            self.assertIn("payload_discoverable", rule)
            self.assertIn("audit_discoverable", rule)
        self.assertTrue(retention_for("superseded")["payload_discoverable"])
        for state in ("faulty", "withdrawn", "legally_restricted"):
            self.assertFalse(retention_for(state)["payload_discoverable"])
        self.assertTrue(retention_for("withdrawn")["audit_discoverable"])
        with self.assertRaises(LifecycleError):
            retention_for("deleted")

    def test_marking_current_clears_channel_and_keeps_audit(self):
        history, ledger = build(2)
        entry = history.mark(rid(2), "faulty", "Corrupted publication found", ledger)
        self.assertIsNone(history.current(CH))
        self.assertTrue(entry["was_current"])
        self.assertEqual(entry["affected_channels"], [CH])
        self.assertEqual(entry["consumer_acknowledgement"], {"duty": "notify", "status": "pending", "acknowledged_by": []})
        self.assertEqual(history.release(rid(2))["state"], "faulty")
        self.assertEqual(history.audit()[-1]["release_id"], rid(2))

    def test_faulty_release_is_not_withdrawal_of_fields(self):
        history, ledger = build(2)
        history.mark(rid(2), "faulty", "Corrupted publication found", ledger)
        self.assertFalse(ledger.withdrawn(fid(1)))

    def test_stronger_state_is_not_lowered_and_bad_input_fails(self):
        history, ledger = build(2)
        history.mark(rid(2), "withdrawn", "Source terms changed", ledger)
        with self.assertRaises(LifecycleError):
            history.mark(rid(2), "faulty", "Corrupted publication found", ledger)
        history.mark(rid(1), "legally_restricted", "Legal hold received", ledger)
        with self.assertRaises(LifecycleError):
            history.mark(rid(1), "withdrawn", "Source terms changed", ledger)
        for args in (("superseded", "A valid reason text"), ("faulty", "short")):
            with self.assertRaises(LifecycleError):
                history.mark(rid(1), *args, ledger)
        with self.assertRaises(LifecycleError):
            history.mark(rid(9), "faulty", "A valid reason text", ledger)
        with self.assertRaises(LifecycleError):
            history.mark(rid(1), "withdrawn", "A valid reason text", ledger, field_ids=[fid(99)])
        with self.assertRaises(LifecycleError):
            history.mark(rid(1), "withdrawn", "A valid reason text", ledger, field_ids=[fid(1), fid(1)])

    def test_sequence_must_increase_across_clear_and_rollback(self):
        history, ledger = build(3)
        history.mark(rid(3), "faulty", "Corrupted publication found", ledger)
        with self.assertRaises(LifecycleError):
            history.promote(rid(4), CH, 3, digest(4), [fid(1)], ledger)
        self.assertEqual(history.rollback(CH, gates(), ledger)["release_id"], rid(2))
        with self.assertRaises(LifecycleError):
            history.promote(rid(4), CH, 3, digest(4), [fid(1)], ledger)
        history.promote(rid(4), CH, 4, digest(4), [fid(1)], ledger)
        self.assertEqual(history.current(CH), rid(4))

    def test_ledger_upgrades_withdrawn_to_legally_restricted(self):
        ledger = WithdrawalLedger()
        ledger.add(frozenset({fid(1)}), "withdrawn")
        ledger.add(frozenset({fid(1)}), "legally_restricted")
        self.assertEqual(ledger.reason(fid(1)), "legally_restricted")
        ledger.add(frozenset({fid(1)}), "withdrawn")
        self.assertEqual(ledger.reason(fid(1)), "legally_restricted")

    def test_audit_outputs_are_isolated_from_caller_mutation(self):
        history, ledger = build(2)
        entry = history.mark(rid(2), "faulty", "Corrupted publication found", ledger)
        entry["affected_channels"].append("urn:pya:synthetic:channel:tampered")
        entry["consumer_acknowledgement"]["status"] = "acknowledged"
        rb = history.rollback(CH, gates(), ledger)
        rb["skipped"].append({"release_id": rid(99), "reason": "tampered"})
        snapshot = history.audit()
        snapshot[-1]["skipped"].clear()
        self.assertEqual(history.audit()[-2]["affected_channels"], [CH])
        self.assertEqual(history.audit()[-2]["consumer_acknowledgement"]["status"], "pending")
        self.assertEqual(len(history.audit()[-1]["skipped"]), 1)

    def test_bad_promotions_fail(self):
        history, ledger = build(1)
        with self.assertRaises(LifecycleError):
            history.promote(rid(1), CH, 5, digest(5), [fid(1)], ledger)
        with self.assertRaises(LifecycleError):
            history.promote(rid(5), CH, 1, digest(5), [fid(1)], ledger)
        with self.assertRaises(LifecycleError):
            history.promote(rid(5), CH, 5, "ABC", [fid(1)], ledger)
        with self.assertRaises(LifecycleError):
            history.promote(rid(5), CH, 5, digest(5), [fid(1), fid(1)], ledger)


class RollbackTests(unittest.TestCase):
    def test_restore_last_eligible_after_corrupted_publication(self):
        history, ledger = build(3)
        history.mark(rid(3), "faulty", "Corrupted publication found", ledger)
        result = history.rollback(CH, gates(bad_integrity={rid(2)}), ledger)
        self.assertEqual(result["release_id"], rid(1))
        self.assertEqual(result["skipped"], [{"release_id": rid(3), "reason": "state_faulty"},
                                             {"release_id": rid(2), "reason": "integrity_failed"}])
        self.assertEqual(history.current(CH), rid(1))
        actions = [e["action"] for e in history.audit()]
        self.assertEqual(actions[-2:], ["marked", "rolled_back"])
        self.assertEqual(history.release(rid(3))["state"], "faulty")

    def test_latest_valid_release_can_be_ineligible_after_rights_change(self):
        history, ledger = build(3)
        history.mark(rid(3), "faulty", "Corrupted publication found", ledger)
        result = history.rollback(CH, gates(no_rights={rid(2)}), ledger)
        self.assertEqual(result["release_id"], rid(1))
        self.assertIn({"release_id": rid(2), "reason": "rights_not_eligible"}, result["skipped"])

    def test_no_eligible_release_leaves_channel_empty(self):
        history, ledger = build(2)
        history.mark(rid(2), "withdrawn", "Source terms changed", ledger)
        result = history.rollback(CH, gates(no_rights={rid(1)}), ledger)
        self.assertEqual((result["outcome"], result["release_id"]), ("no_eligible_release", None))
        self.assertIsNone(history.current(CH))
        self.assertEqual(history.audit()[-1]["action"], "rollback_no_eligible_release")

    def test_gate_failure_or_wrong_answer_is_not_eligible(self):
        history, ledger = build(2)
        history.mark(rid(2), "faulty", "Corrupted publication found", ledger)
        broken = Gates(rights_eligible=lambda r, f, c: 1 / 0, integrity_ok=lambda r, d: True)
        self.assertEqual(history.rollback(CH, broken, ledger)["outcome"], "no_eligible_release")
        truthy = Gates(rights_eligible=lambda r, f, c: "yes", integrity_ok=lambda r, d: True)
        self.assertEqual(history.rollback(CH, truthy, ledger)["outcome"], "no_eligible_release")

    def test_rollback_needs_gates_and_a_cleared_channel(self):
        history, ledger = build(2)
        with self.assertRaises(LifecycleError):
            history.rollback(CH, gates(), ledger)
        history.mark(rid(2), "faulty", "Corrupted publication found", ledger)
        with self.assertRaises(LifecycleError):
            history.rollback(CH, None, ledger)
        with self.assertRaises(TypeError):
            Gates(rights_eligible=lambda r, f, c: True)

    def test_rollback_skips_release_holding_a_withdrawn_field(self):
        history, ledger = build(3)
        history.mark(rid(3), "faulty", "Corrupted publication found", ledger)
        history.mark(rid(2), "withdrawn", "Source terms changed", ledger, field_ids=[fid(1)])
        result = history.rollback(CH, gates(), ledger)
        self.assertEqual(result["outcome"], "no_eligible_release")
        reasons = {s["release_id"]: s["reason"] for s in result["skipped"]}
        self.assertEqual(reasons[rid(1)], "withdrawn_field")

    def test_withdrawn_release_never_returns_by_rollback(self):
        history, ledger = build(2)
        history.mark(rid(2), "legally_restricted", "Rights holder objection", ledger)
        history.rollback(CH, gates(), ledger)
        history.mark(rid(1), "faulty", "Another fault found", ledger)
        again = history.rollback(CH, gates(), ledger)
        self.assertEqual(again["outcome"], "no_eligible_release")
        self.assertEqual(history.release(rid(2))["state"], "legally_restricted")

    def test_acknowledgement_is_recorded_as_pending_only(self):
        history, ledger = build(2)
        entry = history.mark(rid(2), "withdrawn", "Source terms changed", ledger, field_ids=[fid(12)])
        self.assertEqual(entry["consumer_acknowledgement"]["duty"], "required")
        self.assertEqual(entry["consumer_acknowledgement"]["status"], "pending")
        history.mark(rid(2), "faulty", "Corrupted publication found", ledger)
        self.assertEqual(history.rollback(CH, gates(), ledger)["outcome"], "rolled_back")
        self.assertEqual(history.audit()[-1]["consumer_acknowledgement"]["acknowledged_by"], [])


class LedgerBindingTests(unittest.TestCase):
    def test_a_different_ledger_cannot_bring_a_withdrawn_field_back(self):
        history, ledger = build(1, fields=[fid(1)])
        history.mark(rid(1), "withdrawn", "synthetic withdrawal", ledger)
        with self.assertRaises(LifecycleError):
            history.promote(rid(2), CH, 2, digest(2), [fid(1)], ledger)
        with self.assertRaises(LifecycleError):
            history.promote(rid(3), CH, 3, digest(3), [fid(1)], WithdrawalLedger())
        self.assertIsNone(history.current(CH))
        with self.assertRaises(LifecycleError):
            history.rollback(CH, gates(), WithdrawalLedger())
        with self.assertRaises(LifecycleError):
            history.mark(rid(1), "withdrawn", "synthetic withdrawal", WithdrawalLedger())
        self.assertEqual(history.servable_fields("current", rid(1)), frozenset())

    def test_bound_ledger_serves_without_withdrawn_fields(self):
        history, ledger = build(1, fields=[fid(1), fid(2)])
        history.mark(rid(1), "withdrawn", "synthetic field withdrawal", ledger, field_ids=[fid(1)])
        self.assertEqual(history.servable_fields("current", rid(1)), frozenset({fid(2)}))

    def test_missing_ledger_is_a_fixed_error(self):
        history, _ = build(1)
        for bad in (None, object()):
            with self.assertRaises(LifecycleError):
                history.promote(rid(5), CH, 5, digest(5), [fid(5)], bad)
            with self.assertRaises(LifecycleError):
                history.rollback(CH, gates(), bad)
        with self.assertRaises(LifecycleError):
            ReleaseHistory(ledger=object())


class WithdrawnFieldTests(unittest.TestCase):
    def test_withdrawn_field_blocked_on_every_serving_path(self):
        history, ledger = build(2)
        history.mark(rid(2), "withdrawn", "Source terms changed", ledger, field_ids=[fid(1)])
        for release_id in (rid(1), rid(2)):
            live = history.release(release_id)  # read after the mark, not a stale copy
            for path in SERVING_PATHS:
                served = servable_fields(path, live, ledger)
                self.assertNotIn(fid(1), served, (release_id, path))
                self.assertIn(fid(2), served, (release_id, path))

    def test_partial_withdrawal_keeps_release_and_other_fields(self):
        history, ledger = build(2)
        entry = history.mark(rid(2), "withdrawn", "Source terms changed", ledger, field_ids=[fid(1)])
        self.assertEqual(history.current(CH), rid(2))
        self.assertEqual(history.release(rid(2))["state"], "current")
        self.assertEqual(history.release(rid(1))["state"], "superseded")
        self.assertTrue(ledger.withdrawn(fid(1)))
        self.assertFalse(ledger.withdrawn(fid(2)))
        self.assertEqual(entry["withdrawn_fields"], 1)
        for path in SERVING_PATHS:
            self.assertEqual(servable_fields(path, history.release(rid(2)), ledger),
                             frozenset({fid(2), fid(12)}), path)

    def test_whole_release_withdrawal_still_empties_channel(self):
        history, ledger = build(2)
        history.mark(rid(2), "withdrawn", "Source terms changed", ledger)
        self.assertIsNone(history.current(CH))
        self.assertEqual(history.release(rid(2))["state"], "withdrawn")
        for path in SERVING_PATHS:
            self.assertEqual(servable_fields(path, history.release(rid(2)), ledger), frozenset())

    def test_invalid_subsets_fail_before_any_change(self):
        history, ledger = build(1)
        before = history.audit()
        for fields in ([], [fid(1), fid(1)], [fid(1), fid(99)], [fid(1), []],
                       [fid(1), {}], [fid(1)] * 10_001):
            with self.subTest(first=fields[:2], count=len(fields)), self.assertRaises(LifecycleError):
                history.mark(rid(1), "withdrawn", "Synthetic change", ledger, fields)
        self.assertEqual(history.audit(), before)
        self.assertFalse(ledger.withdrawn(fid(1)))
        self.assertEqual(history.current(CH), rid(1))

    def test_field_level_mark_needs_a_withdrawal_state(self):
        history, ledger = build(2)
        with self.assertRaises(LifecycleError):
            history.mark(rid(2), "faulty", "Corrupted publication found", ledger, field_ids=[fid(1)])
        self.assertEqual(history.current(CH), rid(2))

    def test_stale_snapshot_of_a_restricted_release_serves_nothing(self):
        history, ledger = build(2)
        history.mark(rid(2), "legally_restricted", "Rights holder objection", ledger)
        for path in SERVING_PATHS:
            self.assertEqual(servable_fields(path, history.release(rid(2)), ledger), frozenset())

    def test_withdrawn_field_cannot_return_in_a_new_release(self):
        history, ledger = build(2)
        history.mark(rid(2), "withdrawn", "Source terms changed", ledger)
        with self.assertRaises(LifecycleError):
            history.promote(rid(3), CH, 3, digest(3), [fid(1)], ledger)
        history.promote(rid(3), CH, 3, digest(3), [fid(50)], ledger)
        self.assertEqual(history.current(CH), rid(3))

    def test_ledger_has_no_way_to_remove(self):
        self.assertFalse(any(name in dir(WithdrawalLedger) for name in ("remove", "discard", "clear", "restore", "pop")))

    def test_unknown_path_fails(self):
        history, ledger = build(1)
        with self.assertRaises(LifecycleError):
            servable_fields("mirror", history.release(rid(1)), ledger)

    def test_shared_field_withdrawal_audits_every_affected_channel_and_excludes_unaffected(self):
        ch_shared = "urn:pya:synthetic:channel:shared"
        ch_other = "urn:pya:synthetic:channel:unaffected"
        history, ledger = ReleaseHistory(), WithdrawalLedger()
        history.promote(rid(1), CH, 1, digest(1), [fid(1), fid(2)], ledger)
        history.promote(rid(2), ch_shared, 1, digest(2), [fid(1), fid(3)], ledger)
        history.promote(rid(3), ch_shared, 2, digest(3), [fid(3)], ledger)
        history.promote(rid(4), ch_other, 1, digest(4), [fid(4)], ledger)

        entry = history.mark(rid(1), "legally_restricted", "Rights holder objection", ledger, field_ids=[fid(1)])
        self.assertEqual(entry["affected_channels"], sorted([CH, ch_shared]))
        self.assertNotIn(ch_other, entry["affected_channels"])
        self.assertEqual(servable_fields("current", history.release(rid(1)), ledger), frozenset({fid(2)}))
        self.assertEqual(servable_fields("current", history.release(rid(4)), ledger), frozenset({fid(4)}))

    def test_whole_release_withdrawal_and_faulty_audit_affected_channels(self):
        ch_shared = "urn:pya:synthetic:channel:shared"
        ch_other = "urn:pya:synthetic:channel:unaffected"
        history, ledger = ReleaseHistory(), WithdrawalLedger()
        history.promote(rid(1), CH, 1, digest(1), [fid(1), fid(2)], ledger)
        history.promote(rid(2), ch_shared, 1, digest(2), [fid(2), fid(3)], ledger)
        history.promote(rid(3), ch_other, 1, digest(3), [fid(4)], ledger)

        faulty_entry = history.mark(rid(1), "faulty", "Corrupted publication found", ledger)
        self.assertEqual(faulty_entry["affected_channels"], [CH])

        withdrawn_entry = history.mark(rid(1), "withdrawn", "Source terms changed", ledger)
        self.assertEqual(withdrawn_entry["affected_channels"], sorted([CH, ch_shared]))
        self.assertEqual(servable_fields("current", history.release(rid(2)), ledger), frozenset({fid(3)}))
        self.assertEqual(servable_fields("current", history.release(rid(3)), ledger), frozenset({fid(4)}))

    def test_invalid_ledger_fails_before_mutating_and_unknown_state_serves_nothing(self):
        history, ledger = build(1)
        with self.assertRaises(LifecycleError):
            history.mark(rid(1), "withdrawn", "Source terms changed", None)
        self.assertEqual(history.current(CH), rid(1))
        self.assertEqual(history.release(rid(1))["state"], "current")
        self.assertEqual(servable_fields("current", {**history.release(rid(1)), "state": "draft"}, ledger),
                         frozenset())

    def test_successive_field_withdrawals_audit_field_ids_and_per_channel_ack_scope(self):
        ch_b = "urn:pya:synthetic:channel:partner-b"
        ch_c = "urn:pya:synthetic:channel:partner-c"
        history, ledger = ReleaseHistory(), WithdrawalLedger()
        history.promote(rid(1), CH, 1, digest(1), [fid(1), fid(2), fid(3)], ledger)
        history.promote(rid(2), ch_b, 1, digest(2), [fid(1), fid(4)], ledger)
        history.promote(rid(3), ch_c, 1, digest(3), [fid(2), fid(5)], ledger)

        first = history.mark(rid(1), "withdrawn", "First field withdrawn", ledger, field_ids=[fid(1)])
        second = history.mark(rid(1), "legally_restricted", "Second field restricted", ledger, field_ids=[fid(2)])

        # Mutate returned copies to confirm audit isolation extends to the new fields.
        first["withdrawn_field_ids"].append(fid(99))
        first["field_affected_channels"][fid(1)].append(ch_c)
        first["channel_acknowledgements"][CH]["status"] = "acknowledged"

        marked_events = [e for e in history.audit() if e["action"] == "marked"]
        self.assertEqual(len(marked_events), 2)

        ev1, ev2 = marked_events
        self.assertEqual(ev1["withdrawn_field_ids"], [fid(1)])
        self.assertEqual(ev1["field_affected_channels"], {fid(1): sorted([CH, ch_b])})
        self.assertEqual(ev1["channel_acknowledgements"], {
            CH: {"duty": "required", "status": "pending", "acknowledged_by": [], "field_ids": [fid(1)]},
            ch_b: {"duty": "required", "status": "pending", "acknowledged_by": [], "field_ids": [fid(1)]},
        })

        self.assertEqual(ev2["withdrawn_field_ids"], [fid(2)])
        self.assertEqual(ev2["field_affected_channels"], {fid(2): sorted([CH, ch_c])})
        self.assertEqual(ev2["channel_acknowledgements"], {
            CH: {"duty": "required", "status": "pending", "acknowledged_by": [], "field_ids": [fid(2)]},
            ch_c: {"duty": "required", "status": "pending", "acknowledged_by": [], "field_ids": [fid(2)]},
        })


if __name__ == "__main__":
    unittest.main()
