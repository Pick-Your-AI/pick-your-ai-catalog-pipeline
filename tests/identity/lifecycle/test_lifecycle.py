"""Synthetic lifecycle tests: edges, supersession, tombstones, atomic rejection."""
import copy
import unittest

from src.identity.lifecycle import (EFFECTS, LifecycleError, apply_events, effects_for, impact,
                                    new_graph, tombstone)


def sid(name):
    return f"synthetic:{name}"


def reg(name, kind, n=0, revision=1):
    return {"schema_version": "0.1-draft", "synthetic": True, "event_id": sid(f"ev-reg-{name}-{n}"),
            "event_type": "entity_registered", "entity_id": sid(name), "entity_kind": kind,
            "revision": revision}


def rel(rid, rtype, src, dst, n=0, **kw):
    value = {"schema_version": "0.1-draft", "synthetic": True, "event_id": sid(f"ev-{rid}-{n}"),
             "event_type": "relation_added", "relation_id": sid(rid), "relation_type": rtype,
             "from_id": sid(src), "to_id": sid(dst), "from_revision": 1, "to_revision": 1,
             "evidence_ids": [sid("evidence-1")], "effective_from": "2026-01-01"}
    value.update(kw)
    return value


def life(name, state, reason, n=0, replacement=None, date="2026-06-01"):
    value = {"schema_version": "0.1-draft", "synthetic": True, "event_id": sid(f"ev-life-{name}-{state}-{n}".replace("_", "-")),
             "event_type": "lifecycle_changed", "entity_id": sid(name), "new_state": state,
             "reason_code": reason, "replacement_known": replacement is not None, "effective_date": date}
    if replacement is not None:
        value["replacement_id"] = sid(replacement)
    return value


def base_graph():
    return apply_events(new_graph(), [
        reg("fam", "family"), reg("rel-a", "release"), reg("rel-b", "release"),
        reg("art", "artifact"), reg("off", "offer"), reg("prov", "provider"),
        reg("bench", "benchmark"), reg("build", "build"), reg("exp", "export"),
        rel("r-rel-a", "release_of", "rel-a", "fam"), rel("r-art", "artifact_of", "art", "rel-a"),
        rel("r-off", "offer_of", "off", "art"), rel("r-bench", "benchmark_of", "bench", "art"),
        rel("r-build", "build_uses", "build", "off"), rel("r-exp", "export_includes", "exp", "build"),
    ])


class RelationTests(unittest.TestCase):
    def test_edge_keeps_revisions_evidence_and_dates(self):
        edge = base_graph()["relations"][sid("r-art")]
        self.assertEqual((edge["from_revision"], edge["to_revision"], edge["effective_from"]), (1, 1, "2026-01-01"))
        self.assertEqual(edge["evidence_ids"], [sid("evidence-1")])

    def test_dangling_wrong_kind_and_revision_rejected(self):
        g = base_graph()
        for event in (rel("r-x", "offer_of", "off", "missing"),
                      rel("r-x", "offered_by", "off", "art"),
                      rel("r-x", "benchmark_of", "bench", "rel-a", to_revision=2)):
            with self.subTest(event=event["relation_id"], to=event["to_id"]):
                with self.assertRaises(LifecycleError):
                    apply_events(g, [event])

    def test_evidence_is_required(self):
        with self.assertRaises(LifecycleError):
            apply_events(base_graph(), [rel("r-x", "offered_by", "off", "prov", evidence_ids=[])])

    def test_multiplicity_and_cycle_rejected(self):
        g = apply_events(base_graph(), [reg("fam2", "family")])
        with self.assertRaises(LifecycleError):
            apply_events(g, [rel("r-dup", "release_of", "rel-a", "fam2")])
        g = apply_events(g, [rel("s1", "supersedes", "rel-b", "rel-a")])
        with self.assertRaises(LifecycleError):
            apply_events(g, [rel("s2", "supersedes", "rel-a", "rel-b")])
        with self.assertRaises(LifecycleError):
            apply_events(g, [rel("s3", "supersedes", "rel-a", "rel-a")])

    def test_ended_relation_keeps_history_and_frees_slot(self):
        g = apply_events(base_graph(), [reg("fam2", "family"), {
            "schema_version": "0.1-draft", "synthetic": True, "event_id": sid("ev-end"),
            "event_type": "relation_ended", "relation_id": sid("r-rel-a"), "effective_to": "2026-03-01"}])
        self.assertFalse(g["relations"][sid("r-rel-a")]["active"])
        apply_events(g, [rel("r-new", "release_of", "rel-a", "fam2", n=1)])


class LifecycleStateTests(unittest.TestCase):
    def test_states_have_distinct_effects(self):
        effects = {k: tuple(sorted(v.items())) for k, v in EFFECTS.items()}
        self.assertEqual(len(set(effects.values())), len(EFFECTS))
        self.assertTrue(EFFECTS["deprecated"]["public_content"])
        self.assertFalse(EFFECTS["unavailable"]["tombstone"])
        self.assertTrue(EFFECTS["removed"]["tombstone"])

    def test_deprecated_blocks_new_relations_but_keeps_old(self):
        g = apply_events(base_graph(), [life("art", "deprecated", "vendor_deprecation")])
        self.assertTrue(g["relations"][sid("r-art")]["active"])
        with self.assertRaises(LifecycleError):
            apply_events(g, [rel("r-new", "benchmark_of", "bench", "art", n=1)])

    def test_illegal_transitions_rejected(self):
        g = apply_events(base_graph(), [life("art", "rights_withdrawn", "rights_withdrawn")])
        for state in ("active", "deprecated", "removed"):
            with self.subTest(state=state), self.assertRaises(LifecycleError):
                apply_events(g, [life("art", state, "restored", n=2)])

    def test_unavailable_can_be_restored(self):
        g = apply_events(base_graph(), [life("art", "unavailable", "temporarily_unavailable", date="2026-06-01")])
        g = apply_events(g, [life("art", "active", "restored", date="2026-06-05")])
        self.assertEqual(effects_for(g, sid("art"))["state"], "active")
        transitions = [e for e in g["events"] if e["event_type"] == "lifecycle_changed"]
        self.assertEqual(len(transitions), 2)
        self.assertEqual(transitions[0]["entity_id"], sid("art"))
        self.assertEqual(transitions[0]["prior"], {
            "state": "active", "reason_code": None, "replacement_id": None,
            "replacement_known": False, "effective_date": None,
        })
        self.assertEqual(transitions[1]["entity_id"], sid("art"))
        self.assertEqual((transitions[1]["from_state"], transitions[1]["to_state"]), ("unavailable", "active"))
        self.assertEqual(transitions[1]["prior"], {
            "state": "unavailable", "reason_code": "temporarily_unavailable", "replacement_id": None,
            "replacement_known": False, "effective_date": "2026-06-01",
        })

    def test_lifecycle_transition_rejects_earlier_date_atomically(self):
        g = apply_events(base_graph(), [life("rel-a", "deprecated", "superseded", replacement="rel-b", date="2026-06-10")])
        before = copy.deepcopy(g)
        with self.assertRaises(LifecycleError):
            apply_events(g, [life("rel-a", "removed", "superseded", replacement="rel-b", date="2026-06-09")])
        self.assertEqual(g, before)
        # Same-day subsequent transition remains accepted.
        g = apply_events(g, [life("rel-a", "removed", "superseded", replacement="rel-b", date="2026-06-10")])
        last = g["events"][-1]
        self.assertEqual(last["entity_id"], sid("rel-a"))
        self.assertEqual(last["prior"], {
            "state": "deprecated", "reason_code": "superseded", "replacement_id": sid("rel-b"),
            "replacement_known": True, "effective_date": "2026-06-10",
        })


class TombstoneTests(unittest.TestCase):
    def test_tombstone_with_known_replacement(self):
        g = apply_events(base_graph(), [life("rel-a", "removed", "superseded", replacement="rel-b")])
        t = tombstone(g, sid("rel-a"))
        self.assertEqual((t["state"], t["reason_code"], t["replacement_known"], t["replacement_id"]),
                         ("removed", "superseded", True, sid("rel-b")))

    def test_tombstone_without_replacement_says_so(self):
        g = apply_events(base_graph(), [life("art", "removed", "upstream_source_deleted")])
        t = tombstone(g, sid("art"))
        self.assertFalse(t["replacement_known"])
        self.assertIsNone(t["replacement_id"])

    def test_tombstone_exposes_no_content_fields(self):
        g = apply_events(base_graph(), [life("art", "rights_withdrawn", "rights_withdrawn")])
        self.assertEqual(set(tombstone(g, sid("art"))), {
            "entity_id", "state", "reason_code", "effective_date", "replacement_known",
            "replacement_id", "synthetic"})

    def test_replacement_later_withdrawn_is_not_named(self):
        g = apply_events(base_graph(), [life("rel-a", "removed", "superseded", replacement="rel-b")])
        g = apply_events(g, [life("rel-b", "rights_withdrawn", "rights_withdrawn")])
        t = tombstone(g, sid("rel-a"))
        self.assertTrue(t["replacement_known"])
        self.assertIsNone(t["replacement_id"])

    def test_active_entity_has_no_tombstone_and_replacement_rules(self):
        g = base_graph()
        with self.assertRaises(LifecycleError):
            tombstone(g, sid("art"))
        for event in (life("rel-a", "removed", "superseded", replacement="missing"),
                      life("rel-a", "removed", "superseded", replacement="art"),
                      life("rel-a", "removed", "superseded", replacement="rel-a")):
            with self.subTest(replacement=event["replacement_id"]), self.assertRaises(LifecycleError):
                apply_events(g, [event])
        bad = life("rel-a", "removed", "superseded")
        bad["replacement_known"] = True
        with self.assertRaises(LifecycleError):
            apply_events(g, [bad])

    def test_replacement_cycle_rejected(self):
        g = apply_events(base_graph(), [life("rel-a", "deprecated", "superseded", replacement="rel-b")])
        with self.assertRaises(LifecycleError):
            apply_events(g, [life("rel-b", "deprecated", "superseded", replacement="rel-a")])


class ImpactAndAtomicTests(unittest.TestCase):
    def test_impact_traces_offers_benchmarks_builds_exports(self):
        found = {i["entity_id"]: i["kind"] for i in impact(base_graph(), sid("art"))}
        self.assertEqual(found, {sid("off"): "offer", sid("bench"): "benchmark",
                                 sid("build"): "build", sid("exp"): "export"})

    def test_impact_of_leaf_is_empty_and_unknown_rejected(self):
        self.assertEqual(impact(base_graph(), sid("exp")), [])
        with self.assertRaises(LifecycleError):
            impact(base_graph(), sid("nope"))

    def test_partial_batch_is_all_or_nothing(self):
        g = base_graph()
        before = copy.deepcopy(g)
        with self.assertRaises(LifecycleError):
            apply_events(g, [life("art", "deprecated", "vendor_deprecation"),
                             life("off", "removed", "upstream_source_deleted"),
                             rel("r-bad", "offer_of", "off", "missing")])
        self.assertEqual(g, before)

    def test_duplicate_event_and_unknown_fields_rejected(self):
        g = base_graph()
        with self.assertRaises(LifecycleError):
            apply_events(g, [reg("x1", "family"), reg("x2", "family", n=0) | {"event_id": sid("ev-reg-x1-0")}])
        extra = reg("x3", "family") | {"note": "free text"}
        with self.assertRaises(LifecycleError):
            apply_events(g, [extra])

    def test_error_message_has_no_submitted_value(self):
        token = "unique-token-77"
        with self.assertRaises(LifecycleError) as caught:
            apply_events(base_graph(), [reg("x1", "family") | {"entity_id": token}])
        self.assertNotIn(token, str(caught.exception))

    def test_input_graph_is_not_mutated(self):
        g = base_graph()
        before = copy.deepcopy(g)
        apply_events(g, [life("art", "deprecated", "vendor_deprecation")])
        self.assertEqual(g, before)

    def test_impossible_calendar_dates_rejected(self):
        g = base_graph()
        for bad_date in ("2026-02-30", "2026-99-99", "2025-02-29"):
            with self.subTest(bad_date=bad_date):
                with self.assertRaises(LifecycleError):
                    apply_events(g, [rel("r-bad-date", "benchmark_of", "bench", "rel-b", effective_from=bad_date)])
                with self.assertRaises(LifecycleError):
                    apply_events(g, [life("art", "deprecated", "vendor_deprecation", date=bad_date)])
                with self.assertRaises(LifecycleError):
                    apply_events(g, [{
                        "schema_version": "0.1-draft", "synthetic": True, "event_id": sid("ev-end-bad"),
                        "event_type": "relation_ended", "relation_id": sid("r-art"), "effective_to": bad_date,
                    }])

    def test_cross_kind_supersedes_and_duplicate_active_edges_rejected(self):
        g = base_graph()
        with self.assertRaises(LifecycleError):
            apply_events(g, [rel("r-cross-super", "supersedes", "off", "fam")])
        with self.assertRaises(LifecycleError):
            apply_events(g, [rel("r-bench-dup", "benchmark_of", "bench", "art")])

    def test_relation_evidence_ids_are_copied(self):
        ev = rel("r-copy", "benchmark_of", "bench", "rel-a")
        g = apply_events(base_graph(), [ev])
        ev["evidence_ids"].append(sid("evidence-mutated"))
        self.assertEqual(g["relations"][sid("r-copy")]["evidence_ids"], [sid("evidence-1")])

    def test_unavailable_replacement_and_state_reason_constraints_rejected(self):
        g = apply_events(base_graph(), [life("rel-b", "unavailable", "temporarily_unavailable")])
        with self.assertRaises(LifecycleError):
            apply_events(g, [life("rel-a", "removed", "superseded", replacement="rel-b")])
        with self.assertRaises(LifecycleError):
            apply_events(g, [life("rel-a", "removed", "restored")])
        with self.assertRaises(LifecycleError):
            apply_events(g, [life("rel-b", "active", "restored", replacement="rel-a")])
        with self.assertRaises(LifecycleError):
            apply_events(g, [life("rel-a", "rights_withdrawn", "restored")])


if __name__ == "__main__":
    unittest.main()
