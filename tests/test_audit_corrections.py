"""Synthetic correction-history tests; no real actor, review or release."""
from dataclasses import replace
import hashlib
import json
import unittest

from src.audit import chain
from src.audit.corrections import CorrectionError, encode_event, history, record

CHAIN = "urn:pya:synthetic:audit:corrections"
OBJ = "urn:pya:synthetic:claim:price"
V1 = b'{"value":"1.00"}'
V2 = b'{"value":"1.20"}'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def event(n, stage="attempted", kind="review", outcome="succeeded", actor="a",
          role="system", data=V1, start="2026-01-01T00:00:00Z", **extra):
    body = {
        "schema_version": "audit-event-draft-0.1.0", "synthetic": True,
        "publication_eligible": False,
        "event_id": f"urn:pya:synthetic:event:{n}", "kind": kind, "stage": stage,
        "outcome": outcome,
        "actor": {"ref": f"urn:pya:synthetic:actor:{actor}", "role": role,
                  "authority_scope": "synthetic test scope", "authenticated": False},
        "subject": {"object_id": OBJ, "object_sha256": sha(data)},
        "effective_from": start,
    }
    body.update(extra)
    return body


class Log:
    def __init__(self):
        self.entries = ()

    def add(self, ev, data=V1):
        head = self.entries[-1].digest if self.entries else chain.empty_head(CHAIN)
        self.entries = record(self.entries, chain_id=CHAIN, expected_head=head,
                              expected_count=len(self.entries), event=ev,
                              object_bytes=data)
        return self

    def args(self):
        return dict(chain_id=CHAIN, expected_head=self.entries[-1].digest,
                    expected_count=len(self.entries))

    def ref(self, n):
        for entry in self.entries:
            if f":event:{n}\"" in entry.event.decode():
                return {"event_id": f"urn:pya:synthetic:event:{n}",
                        "event_sha256": sha(entry.event)}


class StageTests(unittest.TestCase):
    def test_stages_need_order_and_a_different_reviewer(self):
        log = Log()
        with self.assertRaises(CorrectionError):  # accepted without attempt
            log.add(event(1, "accepted", actor="r", role="reviewer"))
        log.add(event(1, "planned")).add(event(2, "attempted", actor="a"))
        with self.assertRaises(CorrectionError):  # self-acceptance
            log.add(event(3, "accepted", actor="a", role="reviewer"))
        with self.assertRaises(CorrectionError):  # not a reviewer role
            log.add(event(3, "accepted", actor="r", role="system"))
        log.add(event(3, "accepted", actor="r", role="reviewer"))
        with self.assertRaises(CorrectionError):  # released needs the same object
            log.add(event(4, "released", data=V2), data=V2)
        log.add(event(4, "released"))
        self.assertEqual(len(log.entries), 4)

    def test_failed_attempt_cannot_be_accepted(self):
        log = Log().add(event(1, "attempted", outcome="failed", reason="bad input"))
        with self.assertRaises(CorrectionError):
            log.add(event(2, "accepted", actor="r", role="reviewer"))

    def test_acceptance_uses_the_attempt_that_starts_last(self):
        january = event(1, actor="r", start="2026-01-01T00:00:00Z")
        march = event(2, actor="a", start="2026-03-01T00:00:00Z")
        for first, second in ((january, march), (march, january)):
            with self.subTest(first=first["event_id"]):
                log = Log().add(first).add(second)
                with self.assertRaisesRegex(CorrectionError, "cannot start before"):
                    log.add(event(3, "accepted", actor="b", role="reviewer",
                                  start="2026-02-01T00:00:00Z"))
                with self.assertRaisesRegex(CorrectionError, "cannot reuse the actor"):
                    log.add(event(3, "accepted", actor="a", role="reviewer",
                                  start="2026-04-01T00:00:00Z"))
                # The January actor did not make the March attempt and may accept it.
                log.add(event(3, "accepted", actor="r", role="reviewer",
                              start="2026-04-01T00:00:00Z"))

    def test_attempts_with_the_same_start_use_the_one_recorded_last(self):
        log = Log().add(event(1, actor="a")).add(event(2, actor="b"))
        log.add(event(3, actor="a", data=V2), data=V2)  # other bytes, so no match for V1
        with self.assertRaisesRegex(CorrectionError, "cannot reuse the actor"):
            log.add(event(4, "accepted", actor="b", role="reviewer"))
        log.add(event(4, "accepted", actor="a", role="reviewer"))

    def test_hash_and_identity_checks(self):
        log = Log().add(event(1))
        with self.assertRaises(CorrectionError):
            log.add(event(1))  # duplicate event id
        with self.assertRaises(CorrectionError):
            log.add(event(2), data=V2)  # bytes differ from declared hash
        with self.assertRaises(CorrectionError):
            log.add(event(3, effective_until="2026-01-01T00:00:00Z"))


class SchemaTests(unittest.TestCase):
    def test_schema_rejects_unsafe_shapes(self):
        good = event(1)
        encode_event(good)
        bad = [
            {**good, "extra": 1},
            {**good, "synthetic": False},
            {**good, "publication_eligible": True},
            {**good, "kind": "correction"},  # no supersedes or reason
            {**good, "outcome": "failed"},  # no reason
            {**good, "outcome": "withdrawn", "reason": "x"},  # no supersedes
            {**good, "effective_from": "2026-01-01"},
            {**good, "effective_from": "2026-01-01T00:00:00Z\n"},
            {**good, "actor": {**good["actor"], "authenticated": True}},
            {**good, "event_id": "urn:pya:real:event:1"},
        ]
        for item in bad:
            with self.subTest(item=item), self.assertRaises(CorrectionError):
                encode_event(item)

    def test_error_text_does_not_echo_input(self):
        try:
            encode_event({**event(1), "reason": 5, "secret-field": "SECRETVALUE"})
        except CorrectionError as error:
            self.assertNotIn("SECRETVALUE", str(error))


class CorrectionTests(unittest.TestCase):
    def failed_log(self):
        return Log().add(event(1, "attempted", outcome="failed", reason="wrong unit"))

    def test_correction_keeps_failed_evidence_and_closes_interval(self):
        log = self.failed_log()
        log.add(event(2, "attempted", kind="correction", data=V2,
                      start="2026-02-01T00:00:00Z", reason="unit corrected",
                      supersedes=log.ref(1)), data=V2)
        rows = history(log.entries, **log.args(), object_id=OBJ)
        self.assertEqual([r["event_id"][-1] for r in rows], ["1", "2"])
        self.assertEqual(rows[0]["outcome"], "failed")
        self.assertEqual(rows[0]["object_sha256"], sha(V1))
        self.assertEqual(rows[0]["effective_until"], "2026-02-01T00:00:00Z")
        self.assertEqual(rows[0]["superseded_by"], "urn:pya:synthetic:event:2")
        self.assertEqual(rows[0]["reason"], "wrong unit")
        self.assertEqual(rows[0]["supersession_reason"], "unit corrected")
        self.assertIsNone(rows[1]["superseded_by"])
        # The original bytes are still in the chain.
        self.assertEqual(log.entries[0].affected_objects[0][1], V1)

    def test_correction_rules(self):
        log = self.failed_log()
        ref = log.ref(1)
        cases = [
            event(2, kind="correction", data=V2, reason="r",
                  supersedes={**ref, "event_sha256": "0" * 64}),  # wrong hash
            event(2, kind="correction", data=V2, reason="r",
                  supersedes={**ref, "event_id": "urn:pya:synthetic:event:9"}),
            event(2, kind="correction", data=V2, reason="r", supersedes=ref,
                  start="2025-12-31T00:00:00Z"),  # starts before target
            event(2, kind="correction", outcome="failed", reason="r",
                  supersedes=ref),  # no change at all
        ]
        for item in cases:
            data = V2 if item["subject"]["object_sha256"] == sha(V2) else V1
            with self.subTest(item=item), self.assertRaises(CorrectionError):
                log.add(item, data=data)
        self.assertEqual(len(log.entries), 1)

    def test_no_double_supersession_and_withdrawal_keeps_record(self):
        log = self.failed_log()
        log.add(event(2, kind="correction", data=V2, reason="r", supersedes=log.ref(1),
                      start="2026-02-01T00:00:00Z"), data=V2)
        with self.assertRaises(CorrectionError):
            log.add(event(3, kind="correction", data=V2, outcome="failed", reason="r",
                          supersedes=log.ref(1), start="2026-03-01T00:00:00Z"), data=V2)
        log.add(event(3, "attempted", outcome="withdrawn", data=V2, reason="withdrawn",
                      supersedes=log.ref(2), start="2026-03-01T00:00:00Z"), data=V2)
        rows = history(log.entries, **log.args(), object_id=OBJ)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1]["superseded_by"], "urn:pya:synthetic:event:3")

    def test_correction_stage_progression_and_reviewer_separation(self):
        log = self.failed_log()
        ref = log.ref(1)
        for stage, role, actor, extra in (
            ("planned", "system", "a", {}),
            ("attempted", "system", "a", {}),
            ("accepted", "system", "a", {"supersedes": ref}),
            ("accepted", "reviewer", "r", {"supersedes": ref}),
            ("released", "system", "a", {"supersedes": ref}),
            ("accepted", "reviewer", "r", {}),
            ("released", "system", "a", {}),
        ):
            with self.subTest(stage=stage, role=role, actor=actor, extra=extra), self.assertRaises(CorrectionError):
                log.add(event(2, stage, kind="correction", actor=actor, role=role,
                              data=V2, start="2026-02-01T00:00:00Z", reason="orphan_or_bypass",
                              **extra), data=V2)

        log.add(event(2, "attempted", kind="correction", actor="a", data=V2,
                      start="2026-02-01T00:00:00Z", reason="fix", supersedes=ref), data=V2)
        with self.assertRaises(CorrectionError):  # non-reviewer role
            log.add(event(3, "accepted", kind="correction", actor="r", role="system",
                          data=V2, start="2026-02-02T00:00:00Z", reason="accept"), data=V2)
        with self.assertRaises(CorrectionError):  # reuses attempt actor
            log.add(event(3, "accepted", kind="correction", actor="a", role="reviewer",
                          data=V2, start="2026-02-02T00:00:00Z", reason="accept"), data=V2)
        with self.assertRaises(CorrectionError):  # released before accepted
            log.add(event(3, "released", kind="correction", actor="a",
                          data=V2, start="2026-02-02T00:00:00Z", reason="release"), data=V2)
        log.add(event(3, "accepted", kind="correction", actor="r", role="reviewer",
                      data=V2, start="2026-02-02T00:00:00Z", reason="accept"), data=V2)
        log.add(event(4, "released", kind="correction", actor="a",
                      data=V2, start="2026-02-03T00:00:00Z", reason="release"), data=V2)
        rows = history(log.entries, **log.args(), object_id=OBJ)
        self.assertEqual([r["stage"] for r in rows], ["attempted", "attempted", "accepted", "released"])
        self.assertEqual(rows[0]["superseded_by"], "urn:pya:synthetic:event:2")
        self.assertIsNone(rows[1]["superseded_by"])
        self.assertIsNone(rows[2]["superseded_by"])
        self.assertIsNone(rows[3]["superseded_by"])

    def test_decision_stage_cannot_start_before_prior_stage(self):
        log = Log().add(event(1, "attempted", start="2026-02-01T00:00:00Z"))
        with self.assertRaises(CorrectionError):
            log.add(event(2, "accepted", actor="r", role="reviewer", start="2026-01-01T00:00:00Z"))
        log.add(event(2, "accepted", actor="r", role="reviewer", start="2026-02-01T00:00:00Z"))

    def test_correction_stage_advance_cannot_start_before_prior_stage(self):
        log = self.failed_log()
        log.add(event(2, "planned", kind="correction", actor="a", data=V2,
                      start="2026-01-05T00:00:00Z", reason="fix", supersedes=log.ref(1)), data=V2)
        with self.assertRaises(CorrectionError):
            log.add(event(3, "attempted", kind="correction", actor="a", data=V2,
                          start="2025-01-01T00:00:00Z", reason="fix"), data=V2)
        log.add(event(3, "attempted", kind="correction", actor="a", data=V2,
                      start="2026-01-05T00:00:00Z", reason="fix"), data=V2)

    def correct(self, log, n, stage, data, month, kind="correction", **extra):
        if stage == "accepted":
            extra = {"actor": "r", "role": "reviewer", **extra}
        log.add(event(n, stage, kind=kind, data=data, reason="fix",
                      start=f"2026-{month:02}-01T00:00:00Z", **extra), data=data)

    def test_replaced_correction_cannot_be_advanced(self):
        log, v3 = self.failed_log(), b'{"value":"1.40"}'
        self.correct(log, 2, "planned", V2, 2, supersedes=log.ref(1))
        self.correct(log, 3, "attempted", V2, 3)
        self.correct(log, 4, "accepted", V2, 4)
        self.correct(log, 5, "attempted", v3, 5, supersedes=log.ref(4))
        # Plan 2 and attempt 3 are not superseded themselves, but their correction is replaced.
        for stage in ("attempted", "accepted", "released"):
            with self.subTest(stage=stage), self.assertRaisesRegex(CorrectionError, "advance a prior"):
                self.correct(log, 6, stage, V2, 6)
        with self.assertRaisesRegex(CorrectionError, "needs a prior"):
            self.correct(log, 6, "accepted", V2, 6, supersedes=log.ref(5))
        # Going back to V2 takes a new correction, and the old acceptance does not count for it.
        self.correct(log, 6, "attempted", V2, 6, supersedes=log.ref(5))
        with self.assertRaisesRegex(CorrectionError, "advance a prior"):
            self.correct(log, 7, "released", V2, 7)
        self.correct(log, 7, "accepted", V2, 7)
        self.correct(log, 8, "released", V2, 8)
        rows = history(log.entries, **log.args(), object_id=OBJ)
        self.assertEqual([r["event_id"][-1] for r in rows], list("12345678"))
        self.assertEqual([r["object_sha256"] for r in rows],
                         [sha(data) for data in (V1, V2, V2, V2, v3, V2, V2, V2)])

    def test_correction_stays_active_until_its_bytes_are_replaced(self):
        log = self.failed_log()
        self.correct(log, 2, "attempted", V2, 2, supersedes=log.ref(1))
        # Another kind of event or a correction to another object does not replace it.
        other = {"object_id": "urn:pya:synthetic:claim:other", "object_sha256": sha(V1)}
        self.correct(log, 3, "attempted", V1, 3, kind="rights")
        self.correct(log, 4, "attempted", V1, 3, kind="review", subject=other)
        self.correct(log, 5, "attempted", V1, 3, outcome="failed", subject=other,
                     supersedes=log.ref(4))
        # Another outcome for the same bytes does not either.
        self.correct(log, 6, "accepted", V2, 4, outcome="failed")
        self.correct(log, 7, "accepted", V2, 5, supersedes=log.ref(6))
        self.correct(log, 8, "accepted", V2, 6, outcome="withdrawn", supersedes=log.ref(7))
        with self.assertRaisesRegex(CorrectionError, "advance a prior"):
            self.correct(log, 9, "released", V2, 7)  # its only acceptance is withdrawn
        self.correct(log, 9, "accepted", V2, 7)
        self.correct(log, 10, "released", V2, 8)
        self.assertEqual(len(log.entries), 10)

    def test_correction_on_completed_multistage_history_must_target_latest_event(self):
        log = self.failed_log()
        log.add(event(2, "attempted", kind="correction", actor="a", data=V2,
                      start="2026-02-01T00:00:00Z", reason="fix", supersedes=log.ref(1)), data=V2)
        log.add(event(3, "accepted", kind="correction", actor="r", role="reviewer", data=V2,
                      start="2026-02-02T00:00:00Z", reason="accept"), data=V2)
        log.add(event(4, "released", kind="correction", actor="a", data=V2,
                      start="2026-02-03T00:00:00Z", reason="release"), data=V2)
        other_obj = "urn:pya:synthetic:claim:other"
        other_ev = event(5, "planned", actor="a", data=V1, start="2026-02-04T00:00:00Z")
        other_ev["subject"]["object_id"] = other_obj
        log.add(other_ev, data=V1)

        v3 = b'{"value":"1.40"}'
        # Older unsuperseded stages (attempted=2, accepted=3) cannot be targeted once released (4) exists.
        for stale_event in (2, 3):
            with self.subTest(stale_event=stale_event), self.assertRaises(CorrectionError):
                log.add(event(6, "attempted", kind="correction", actor="a", data=v3,
                              start="2026-02-05T00:00:00Z", reason="stale target",
                              supersedes=log.ref(stale_event)), data=v3)

        # Targeting the latest event for OBJ (event 4) succeeds even after an unrelated object event.
        log.add(event(6, "attempted", kind="correction", actor="a", data=v3,
                      start="2026-02-05T00:00:00Z", reason="update released",
                      supersedes=log.ref(4)), data=v3)
        rows = history(log.entries, **log.args(), object_id=OBJ)
        self.assertEqual(rows[-2]["superseded_by"], "urn:pya:synthetic:event:6")
        self.assertIsNone(rows[-1]["superseded_by"])

    def test_snapshot_with_an_untyped_event_is_refused(self):
        # The chain itself accepts any JSON object as an event.
        for untyped in (b'{"id":"urn:pya:synthetic:event:example","state":"attempted"}',
                        json.dumps({**event(1), "synthetic": False}).encode()):
            entries = chain.append((), chain_id=CHAIN, event=untyped, affected_objects={OBJ: V1},
                                   expected_head=chain.empty_head(CHAIN), expected_count=0)
            args = dict(chain_id=CHAIN, expected_head=entries[-1].digest, expected_count=1)
            with self.subTest(untyped=untyped, call="history"), self.assertRaises(CorrectionError):
                history(entries, **args, object_id=OBJ)
            with self.subTest(untyped=untyped, call="record"), self.assertRaises(CorrectionError):
                record(entries, **args, event=event(2), object_bytes=V1)

    def test_tampering_is_detected(self):
        log = self.failed_log()
        log.add(event(2, kind="correction", data=V2, reason="r", supersedes=log.ref(1),
                      start="2026-02-01T00:00:00Z"), data=V2)
        args = log.args()
        forged = replace(log.entries[0], event=log.entries[0].event.replace(b"failed", b"succeeded"))
        for snapshot in ((forged,) + log.entries[1:], log.entries[1:], log.entries[:1],
                         (log.entries[1], log.entries[0])):
            with self.subTest(n=len(snapshot)), self.assertRaises(chain.ChainError):
                history(snapshot, **args, object_id=OBJ)


if __name__ == "__main__":
    unittest.main()
