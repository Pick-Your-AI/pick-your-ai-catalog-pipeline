"""Synthetic tests for the CP-16 bounded-pilot qualification checklist.

Every candidate, register, permit, review and receipt here is a test double.
None of them selects a pilot or satisfies a real gate.
"""
import contextlib
import copy
import io
import json
from pathlib import Path
import unittest

from src.pilots.qualification import (GATES, PILOT_DECISION_ID, load_decision_register,
                                      main, qualify)

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "synthetic-candidate.json"
DIGEST = "sha256:" + "2" * 64
SRC = {"source_id": "urn:pya:synthetic:source:model-registry",
       "material_id": "urn:pya:synthetic:material:model-registry-export"}


def candidate(**changes):
    c = json.loads(FIXTURE.read_text(encoding="utf-8"))
    c["artifact_digest"] = DIGEST
    c.update(changes)
    return c


def real_candidate():
    """A non-synthetic shape used only to test that synthetic receipts cannot pass."""
    c = candidate(candidate_id="urn:pya:pilot:test-placeholder", synthetic=False,
                  product_id="urn:pya:product:test-placeholder")
    ref = {"source_id": "urn:pya:source:test-placeholder",
           "material_id": "urn:pya:material:test-placeholder"}
    c["sources"][0].update(ref)
    for f in c["fields"]:
        f["sources"] = [dict(ref)]
    return c


def accepted_register(c, *, synthetic=True, prefix="urn:pya:synthetic:"):
    receipt = {
        "reviewer": prefix + "person:reviewer",
        "scope": "decision",
        "url": ("https://source.example.invalid/decisions/D-009" if synthetic
                else "https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/1"),
        "reviewed_commit": "0" * 40,
        "submitted_at": "2026-12-01T00:00:00Z",
        "synthetic": synthetic,
    }
    record = {
        "id": PILOT_DECISION_ID, "status": "Accepted",
        "accepted_by": [prefix + "role:domain-owner"],
        "actual_approvers": [prefix + "person:approver"],
        "evidence": [receipt],
        "selected_pilots": [{"candidate_id": c["candidate_id"], "revision": c["revision"],
                             "slot": c["slot"]}],
    }
    register = {"schema_version": "test", "decisions": [record]}
    if synthetic:
        register["synthetic"] = True
    return register


class Verdict:
    def __init__(self, allowed, refs=()):
        self.allowed = allowed
        self.decision_refs = tuple(refs)


def permit_all(ref="urn:pya:synthetic:decision:permit"):
    calls = []

    def check(request):
        calls.append(request)
        return Verdict(True, [(ref, 1)])
    return check, calls


def review_ok(ref="urn:pya:synthetic:review:one"):
    return lambda candidate_id, revision: ("accepted", ref)


def consumer_ok(ref="urn:pya:synthetic:receipt:one", digest=DIGEST, accepted=True):
    return lambda consumer, candidate_id, revision, artifact_digest: {
        "accepted": accepted, "artifact_digest": digest, "receipt_ref": ref}


def gate(report, name):
    return next(g for g in report.gates if g.gate == name)


def full(c, **overrides):
    rights, _ = permit_all()
    kwargs = {"decision_register": accepted_register(c), "rights_check": rights,
              "review_check": review_ok(), "consumer_check": consumer_ok()}
    kwargs.update(overrides)
    return qualify(c, **kwargs)


class RepositoryRegisterTests(unittest.TestCase):
    def test_current_register_keeps_every_candidate_unqualified(self):
        register = load_decision_register()
        record = next(d for d in register["decisions"] if d["id"] == PILOT_DECISION_ID)
        rights, _ = permit_all()
        report = qualify(candidate(), decision_register=register, rights_check=rights,
                         review_check=review_ok(), consumer_check=consumer_ok())
        selection = gate(report, "selection_decision")
        self.assertEqual(selection.status, "unmet")
        if record["status"] == "Awaiting decision":
            self.assertIn("decision_awaiting", selection.reasons)
            self.assertIn("decision_scope_unrecorded", selection.reasons)
        self.assertEqual(report.outcome, "not_qualified")
        self.assertFalse(report.publication_authority)

    def test_missing_checks_are_unknown_not_met(self):
        report = qualify(candidate(), decision_register=load_decision_register())
        for name in ("field_rights", "review", "consumer_acceptance"):
            self.assertEqual(gate(report, name).status, "unknown")
        self.assertEqual(report.open_gates[0], "selection_decision")

    def test_cli_reports_open_gates_and_fails(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main([str(FIXTURE)])
        self.assertEqual(code, 1)
        document = json.loads(out.getvalue())
        self.assertEqual(document["outcome"], "not_qualified")
        self.assertFalse(document["publication_authority"])
        self.assertEqual([g["gate"] for g in document["gates"]], list(GATES))
        consumer = next(g for g in document["gates"] if g["gate"] == "consumer_acceptance")
        self.assertEqual(consumer["reasons"], ["artifact_unidentified"])


class SyntheticRehearsalTests(unittest.TestCase):
    def test_all_gates_met_is_only_a_synthetic_rehearsal(self):
        report = full(candidate())
        self.assertEqual(report.open_gates, ())
        self.assertEqual(report.outcome, "synthetic_rehearsal_gates_met")
        self.assertEqual(report.work_package, "CP-16.01")
        self.assertEqual(report.withheld_field_indexes, (1,))
        self.assertFalse(report.as_document()["publication_authority"])

    def test_one_missing_check_keeps_the_candidate_unqualified(self):
        for name in ("rights_check", "review_check", "consumer_check"):
            report = full(candidate(), **{name: None})
            self.assertEqual(report.outcome, "not_qualified", name)
            self.assertEqual(len(report.open_gates), 1, name)

    def test_one_rights_request_per_operation_with_withheld_field_kept_out_of_display(self):
        rights, calls = permit_all()
        full(candidate(), rights_check=rights)
        by_op = {call["operation"]: call for call in calls}
        self.assertEqual(set(by_op), {"retrieve", "store", "commercial_display"})
        self.assertEqual(len(by_op["retrieve"]["fields"]), 2)
        self.assertEqual([f["path"] for f in by_op["commercial_display"]["fields"]],
                         ["model.identity.display_name"])
        self.assertTrue(all(call["production"] is False for call in calls))

    def test_synthetic_register_selection_must_name_exact_revision_and_slot(self):
        c = candidate()
        register = accepted_register(c)
        register["decisions"][0]["selected_pilots"][0]["revision"] = 2
        self.assertIn("candidate_not_selected",
                      gate(full(c, decision_register=register), "selection_decision").reasons)
        register = accepted_register(c)
        register["decisions"][0]["selected_pilots"][0]["slot"] = "non_model"
        self.assertIn("candidate_not_selected",
                      gate(full(c, decision_register=register), "selection_decision").reasons)

    def test_decision_without_approvers_or_evidence_or_duplicated_fails(self):
        c = candidate()
        register = accepted_register(c)
        register["decisions"][0]["actual_approvers"] = []
        register["decisions"][0]["evidence"] = []
        reasons = gate(full(c, decision_register=register), "selection_decision").reasons
        self.assertIn("decision_approvers_missing", reasons)
        self.assertIn("decision_evidence_missing", reasons)
        register = accepted_register(c)
        register["decisions"].append(copy.deepcopy(register["decisions"][0]))
        self.assertEqual(gate(full(c, decision_register=register), "selection_decision").reasons,
                         ("decision_duplicated",))
        self.assertEqual(gate(full(c, decision_register=[]), "selection_decision").reasons,
                         ("decision_register_invalid",))
        for bad_item in ("", "   ", None):
            register = accepted_register(c)
            register["decisions"][0]["actual_approvers"] = [bad_item]
            register["decisions"][0]["accepted_by"] = [bad_item]
            register["decisions"][0]["evidence"] = [bad_item]
            reasons = gate(full(c, decision_register=register), "selection_decision").reasons
            self.assertIn("decision_approvers_missing", reasons)
            self.assertIn("decision_evidence_missing", reasons)
        register = accepted_register(c)
        register["decisions"][0]["evidence"] = [{}]
        self.assertIn("decision_evidence_missing",
                      gate(full(c, decision_register=register), "selection_decision").reasons)

    def test_unknown_status_value_fails_closed(self):
        c = candidate()
        register = accepted_register(c)
        register["decisions"][0]["status"] = "Existing accepted boundary"
        self.assertIn("decision_not_accepted",
                      gate(full(c, decision_register=register), "selection_decision").reasons)


class RealCandidateBoundaryTests(unittest.TestCase):
    def test_synthetic_receipts_never_satisfy_a_real_candidate(self):
        c = real_candidate()
        report = full(c)
        self.assertEqual(report.outcome, "not_qualified")
        self.assertIn("synthetic_decision_for_real_candidate",
                      gate(report, "selection_decision").reasons)
        self.assertIn("operation:retrieve:synthetic_permit_for_real_candidate",
                      gate(report, "field_rights").reasons)
        self.assertEqual(gate(report, "review").reasons, ("synthetic_review_for_real_candidate",))
        self.assertEqual(gate(report, "consumer_acceptance").reasons,
                         ("synthetic_receipt_for_real_candidate",))

    def test_real_candidate_sends_production_requests(self):
        rights, calls = permit_all("urn:pya:decision:test-placeholder")
        c = real_candidate()
        full(c, rights_check=rights)
        self.assertTrue(calls and all(call["production"] is True for call in calls))

    def test_logic_can_report_all_gates_met_but_never_publication_authority(self):
        c = real_candidate()
        rights, _ = permit_all("urn:pya:decision:test-placeholder")
        report = full(c, decision_register=accepted_register(c, synthetic=False, prefix="urn:pya:test:"),
                      rights_check=rights, review_check=review_ok("urn:pya:review:test-placeholder"),
                      consumer_check=consumer_ok("urn:pya:receipt:test-placeholder"))
        self.assertEqual(report.outcome, "all_gates_met")
        self.assertFalse(report.publication_authority)

    def test_forged_synthetic_flag_is_rejected(self):
        report = full(candidate(synthetic=False))
        self.assertEqual(gate(report, "shape").reasons, ("synthetic_identity_flag_mismatch",))
        self.assertEqual(report.outcome, "not_qualified")

    def test_real_candidate_rejects_synthetic_product_source_or_material_ids(self):
        cases = []
        c_prod = real_candidate()
        c_prod["product_id"] = "urn:pya:synthetic:product:forged"
        cases.append(("product_id", c_prod))
        c_src = real_candidate()
        c_src["sources"][0]["source_id"] = "urn:pya:synthetic:source:forged"
        cases.append(("source_id", c_src))
        c_mat = real_candidate()
        c_mat["sources"][0]["material_id"] = "urn:pya:synthetic:material:forged"
        cases.append(("material_id", c_mat))
        c_fsrc = real_candidate()
        c_fsrc["fields"][0]["sources"] = [dict(SRC)]
        cases.append(("field_source", c_fsrc))
        for name, item in cases:
            with self.subTest(name):
                report = full(item)
                self.assertEqual(gate(report, "shape").reasons, ("synthetic_identity_flag_mismatch",))
                self.assertTrue(all(g.status == "not_evaluated" for g in report.gates[1:]))
                self.assertEqual(report.outcome, "not_qualified")

    def test_real_candidate_rejects_synthetic_decision_record_or_receipt_boolean(self):
        c = real_candidate()
        rights, _ = permit_all("urn:pya:decision:test-placeholder")

        def run_real(register):
            return full(c, decision_register=register, rights_check=rights,
                        review_check=review_ok("urn:pya:review:test-placeholder"),
                        consumer_check=consumer_ok("urn:pya:receipt:test-placeholder"))

        reg_ev = accepted_register(c, synthetic=False, prefix="urn:pya:test:")
        reg_ev["decisions"][0]["evidence"][0]["synthetic"] = True
        self.assertIn("synthetic_decision_for_real_candidate",
                      gate(run_real(reg_ev), "selection_decision").reasons)

        reg_rec = accepted_register(c, synthetic=False, prefix="urn:pya:test:")
        reg_rec["decisions"][0]["synthetic"] = True
        self.assertIn("synthetic_decision_for_real_candidate",
                      gate(run_real(reg_rec), "selection_decision").reasons)

        reg_refs = accepted_register(c, synthetic=False, prefix="urn:pya:test:")
        reg_refs["decisions"][0]["references"] = ["urn:pya:synthetic:doc:ref"]
        self.assertIn("synthetic_decision_for_real_candidate",
                      gate(run_real(reg_refs), "selection_decision").reasons)

        for bad_item in ("", "   ", None):
            reg_blank = accepted_register(c, synthetic=False, prefix="urn:pya:test:")
            reg_blank["decisions"][0]["actual_approvers"] = [bad_item]
            reg_blank["decisions"][0]["evidence"] = [bad_item]
            reasons = gate(run_real(reg_blank), "selection_decision").reasons
            self.assertIn("decision_approvers_missing", reasons)
            self.assertIn("decision_evidence_missing", reasons)


class DomainAndExclusionTests(unittest.TestCase):
    def test_non_model_slot_needs_non_model_domain(self):
        report = full(candidate(slot="non_model"))
        self.assertEqual(gate(report, "slot_domain").reasons, ("slot_domain_mismatch",))
        c = candidate(slot="non_model", domain="agent_tool")
        report = full(c)
        self.assertEqual(report.outcome, "synthetic_rehearsal_gates_met")
        self.assertEqual(report.work_package, "CP-16.02")
        self.assertEqual(gate(full(candidate(domain="hardware_runtime")), "slot_domain").status,
                         "unmet")

    def test_gpus_io_and_caller_exclusions(self):
        c = candidate()
        c["sources"][0]["source_id"] = "urn:pya:source:gpus-io"
        c["fields"][0]["sources"][0]["source_id"] = "urn:pya:source:gpus-io"
        reasons = gate(full(c), "source_exclusion").reasons
        self.assertIn("source[0]:source_excluded", reasons)
        self.assertIn("field[0]:source_excluded", reasons)
        report = full(candidate(), excluded_sources={SRC["source_id"]})
        self.assertEqual(gate(report, "source_exclusion").status, "unmet")


class ProvenanceTests(unittest.TestCase):
    def reasons(self, c):
        return gate(full(c), "provenance_pin").reasons

    def test_floating_revision_is_not_pinned(self):
        for value in ("main", "latest", "abc123", "sha256:" + "A" * 64):
            c = candidate()
            c["sources"][0]["pinned_revision"] = value
            self.assertIn("source[0]:revision_not_pinned", self.reasons(c))
            self.assertIn("field[0]:source_not_pinned", self.reasons(c))
        c = candidate()
        c["sources"][0]["pinned_revision"] = "a" * 40
        self.assertEqual(self.reasons(c), ())

    def test_locator_must_be_stable_https_without_credentials(self):
        for value in ("http://source.example.invalid/x.json",
                      "https://user:secret@source.example.invalid/x.json",
                      "https://source.example.invalid/x.json?token=abc",
                      "https://source.example.invalid/x.json#part",
                      "https://source.example.invalid/a b.json", "file:///tmp/x.json"):
            c = candidate()
            c["sources"][0]["locator"] = value
            self.assertIn("source[0]:locator_not_stable", self.reasons(c), value)

    def test_access_time_and_field_source_links(self):
        c = candidate()
        c["sources"][0]["accessed_at"] = "2026-12-02T00:00:00Z"
        self.assertIn("source[0]:access_after_as_of", self.reasons(c))
        c = candidate()
        c["sources"][0]["accessed_at"] = "yesterday"
        self.assertIn("source[0]:access_time_invalid", self.reasons(c))
        c = candidate()
        c["fields"][0]["sources"] = [{"source_id": "urn:pya:synthetic:source:other",
                                      "material_id": "urn:pya:synthetic:material:other"}]
        self.assertIn("field[0]:source_not_declared", self.reasons(c))
        c = candidate()
        c["fields"][0]["sources"] = []
        self.assertIn("field[0]:no_source_provenance", self.reasons(c))


class RightsReviewConsumerTests(unittest.TestCase):
    def test_rights_failures(self):
        def boom(request):
            raise RuntimeError("source text must not leak")
        reasons = gate(full(candidate(), rights_check=boom), "field_rights").reasons
        self.assertIn("operation:retrieve:rights_check_failed", reasons)

        def deny_display(request):
            return Verdict(request["operation"] != "commercial_display", [("urn:pya:synthetic:d", 1)])
        self.assertEqual(gate(full(candidate(), rights_check=deny_display), "field_rights").reasons,
                         ("operation:commercial_display:denied",))
        self.assertEqual(gate(full(candidate(), rights_check=lambda r: Verdict(True)),
                              "field_rights").reasons[0], "operation:retrieve:permit_unreferenced")
        self.assertEqual(gate(full(candidate(), rights_check=lambda r: object()),
                              "field_rights").reasons[0], "operation:retrieve:denied")

    def test_review_failures(self):
        c = candidate()
        for check, code in (
                (lambda i, r: ("needs_resolution", "urn:pya:synthetic:review:x"), "review_not_accepted"),
                (lambda i, r: ("accepted", ""), "review_unreferenced"),
                (lambda i, r: "accepted", "review_result_invalid"),
                (lambda i, r: 1 / 0, "review_check_failed")):
            self.assertIn(code, gate(full(c, review_check=check), "review").reasons)

    def test_consumer_failures(self):
        called = []

        def spy(*args):
            called.append(args)
            return {"accepted": True, "artifact_digest": DIGEST, "receipt_ref": "x"}
        report = full(candidate(artifact_digest=None), consumer_check=spy)
        self.assertEqual(gate(report, "consumer_acceptance").reasons, ("artifact_unidentified",))
        self.assertEqual(called, [])
        report = full(candidate(), consumer_check=consumer_ok(digest="sha256:" + "3" * 64))
        self.assertEqual(gate(report, "consumer_acceptance").reasons, ("receipt_digest_mismatch",))
        report = full(candidate(), consumer_check=consumer_ok(accepted=False))
        self.assertEqual(gate(report, "consumer_acceptance").reasons, ("consumer_not_accepted",))
        report = full(candidate(), consumer_check=lambda *a: {"accepted": "yes"})
        self.assertEqual(gate(report, "consumer_acceptance").reasons, ("consumer_result_invalid",))


class ShapeTests(unittest.TestCase):
    def test_malformed_candidates_stop_before_other_gates(self):
        c = candidate()
        del c["consumer"]
        bad = [c, candidate(revision=True), candidate(revision=1.0), candidate(slot="other"),
               candidate(as_of="2026-12-01"), candidate(artifact_digest="md5:abc"),
               candidate(candidate_id="urn:pya:pilot:not-reserved"), {"x": object()}, []]
        for value in bad:
            report = full(value) if isinstance(value, dict) and "candidate_id" in value else qualify(
                value, decision_register={})
            self.assertEqual(report.outcome, "not_qualified")
            self.assertEqual(report.gates[0].status, "unmet")
            self.assertTrue(all(g.status == "not_evaluated" for g in report.gates[1:]))
            self.assertIsNone(report.candidate_id)

    def test_field_rules(self):
        cases = {
            "field[0]:path_invalid": lambda c: c["fields"][0].update(path="model.*"),
            "field[1]:duplicate_path": lambda c: c["fields"][1].update(path=c["fields"][0]["path"]),
            "field[0]:operations_invalid": lambda c: c["fields"][0].update(operations=["publish"]),
            "field[1]:withheld_field_requests_publication":
                lambda c: c["fields"][1].update(operations=["retrieve", "commercial_display"]),
            "field[0]:duplicate_source":
                lambda c: c["fields"][0].update(sources=[dict(SRC), dict(SRC)]),
            "source[0]:shape_invalid": lambda c: c["sources"][0].pop("locator"),
        }
        for code, mutate in cases.items():
            c = candidate()
            mutate(c)
            self.assertIn(code, full(c).gates[0].reasons, code)

    def test_reasons_never_repeat_caller_text(self):
        marker = "CALLER-TEXT-MARKER"
        c = candidate()
        c["fields"][0]["path"] = marker + " *"
        c["sources"][0]["locator"] = "http://" + marker
        text = json.dumps(full(c).as_document())
        self.assertNotIn(marker, text)
        c = candidate()
        c["sources"][0]["locator"] = "http://" + marker.lower() + ".example.invalid/x"
        self.assertNotIn(marker.lower(), json.dumps(full(c).as_document()))

    def test_bare_string_or_bytes_excluded_sources_is_rejected(self):
        for bad in ("urn:pya:source:x", b"urn:pya:source:x"):
            with self.assertRaises(TypeError):
                full(candidate(), excluded_sources=bad)

    def test_invalid_port_in_locator_is_rejected(self):
        c = candidate()
        c["sources"][0]["locator"] = "https://example.invalid:99999/x"
        report = full(c)
        self.assertIn("source[0]:locator_not_stable", gate(report, "provenance_pin").reasons)

    def test_date_only_timestamp_is_rejected(self):
        c = candidate()
        c["as_of"] = "2026-12-01Z"
        self.assertIn("as_of_invalid", gate(full(c), "shape").reasons)
        c2 = candidate()
        c2["sources"][0]["accessed_at"] = "2026-12-01Z"
        self.assertIn("source[0]:access_time_invalid", gate(full(c2), "provenance_pin").reasons)

    def test_cli_returns_2_when_decision_register_cannot_be_read(self):
        import io
        import tempfile
        from contextlib import redirect_stderr
        from unittest.mock import patch
        from src.pilots import qualification

        with tempfile.TemporaryDirectory() as tmp:
            cand_path = Path(tmp) / "candidate.json"
            cand_path.write_text(json.dumps(candidate()), encoding="utf-8")
            stderr = io.StringIO()
            with patch.object(qualification, "load_decision_register", side_effect=OSError("missing")):
                with redirect_stderr(stderr):
                    rc = qualification.main([str(cand_path)])
            self.assertEqual(rc, 2)
            self.assertIn("decision register", stderr.getvalue())


class DraftEvaluatorIntegrationTests(unittest.TestCase):
    """Runs only when the draft source-use evaluator (PR #135) is on the branch."""

    def test_empty_registry_denies_every_operation(self):
        try:
            from src.policy.source_use import evaluate, registry_errors
        except ImportError:
            self.skipTest("draft source-use evaluator not on this branch")
        registry = {
            "schema_version": "catalog-pipeline-source-use-registry-draft-0.1.0",
            "synthetic": True,
            "registry_id": "urn:pya:synthetic:registry:pilot-checklist",
            "decisions": [],
            "standing_exclusions": [],
        }
        self.assertEqual(registry_errors(registry), [])
        denials = {}

        def check(request):
            verdict = evaluate(registry, request)
            denials[request["operation"]] = verdict.reasons
            return verdict

        report = full(candidate(), rights_check=check)
        rights = gate(report, "field_rights")
        self.assertEqual(rights.status, "unmet")
        self.assertEqual(denials, {
            "retrieve": ("field[0]:no_decision", "field[1]:no_decision"),
            "store": ("field[0]:no_decision",),
            "commercial_display": ("field[0]:no_decision",),
        })
        self.assertEqual(rights.reasons, tuple(f"operation:{op}:denied" for op in denials))


if __name__ == "__main__":
    unittest.main()
