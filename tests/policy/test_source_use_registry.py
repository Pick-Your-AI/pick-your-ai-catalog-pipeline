"""CP-03.01 deny-by-default source-use registry tests (synthetic only, no network)."""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from jsonschema import Draft202012Validator

from src.policy.source_use import OPERATIONS, evaluate, load_schema, registry_errors

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "examples" / "synthetic" / "source-decisions.json"
SYN = "urn:pya:synthetic:"
PRODUCT = SYN + "product:offline-preview"
ALPHA = {"source_id": SYN + "source:fictional-alpha", "material_id": SYN + "material:alpha-catalog-page"}
BETA = {"source_id": SYN + "source:fictional-beta", "material_id": SYN + "material:beta-public-page"}
GAMMA = {"source_id": SYN + "source:fictional-gamma", "material_id": SYN + "material:gamma-datasheet"}
UNREGISTERED = {"source_id": SYN + "source:fictional-unregistered", "material_id": SYN + "material:none"}
NOW = "2026-12-01T00:00:00Z"


def registry():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def request(fields, operation="commercial_display", *, product=PRODUCT, as_of=NOW, production=False):
    return {"product_id": product, "operation": operation, "as_of": as_of,
            "production": production, "fields": fields}


def field(path, *sources):
    return {"path": path, "sources": [dict(s) for s in sources]}


def decision(reg, decision_id, revision=None):
    for item in reg["decisions"]:
        if item["id"] == SYN + "decision:" + decision_id and (revision is None or item["revision"] == revision):
            return item
    raise KeyError(decision_id)


class FixtureTests(unittest.TestCase):
    def test_fixture_is_valid_and_synthetic(self):
        reg = registry()
        self.assertEqual(registry_errors(reg), [])
        self.assertIs(reg["synthetic"], True)
        self.assertTrue(all(d["synthetic"] is True for d in reg["decisions"]))

    def test_positive_control_returns_decision_and_notice(self):
        verdict = evaluate(registry(), request([field("identity.name", ALPHA)]))
        self.assertTrue(verdict.allowed, verdict.reasons)
        self.assertEqual(verdict.decision_refs, ((SYN + "decision:alpha-identity", 2),))
        self.assertEqual(verdict.notice_ids, ((SYN + "decision:alpha-identity", "n-credit"),))


class DistinctOperationTests(unittest.TestCase):
    def test_each_operation_is_a_separate_decision(self):
        expected = {"retrieve": True, "store": True, "internal_use": True, "commercial_display": True,
                    "cache": False, "export": False, "redistribute": False}
        self.assertEqual(set(expected), set(OPERATIONS))
        for operation, allowed in expected.items():
            with self.subTest(operation=operation):
                verdict = evaluate(registry(), request([field("identity.name", ALPHA)], operation))
                self.assertIs(verdict.allowed, allowed, verdict.reasons)

    def test_denied_and_unknown_codes_are_kept(self):
        reg = registry()
        self.assertEqual(evaluate(reg, request([field("identity.name", ALPHA)], "export")).reasons,
                         ("field[0]:operation_deny",))
        self.assertEqual(evaluate(reg, request([field("identity.name", ALPHA)], "cache")).reasons,
                         ("field[0]:operation_unknown",))

    def test_permit_for_one_operation_does_not_leak_to_unlisted_operation(self):
        # alpha-spec lists commercial_display as permit; retrieve is unknown.
        verdict = evaluate(registry(), request([field("spec.memory_gib", ALPHA)], "retrieve"))
        self.assertFalse(verdict.allowed)

    def test_revoked_operation_denies(self):
        reg = registry()
        entry = next(e for e in decision(reg, "alpha-identity", 2)["operations"]
                     if e["operation"] == "commercial_display")
        entry["decision"] = "revoked"
        verdict = evaluate(reg, request([field("identity.name", ALPHA)]))
        self.assertEqual(verdict.reasons, ("field[0]:operation_revoked",))


class FieldScopeTests(unittest.TestCase):
    def test_identifier_metadata_does_not_authorize_cards_files_or_endpoint_pricing(self):
        for path in ("listing.card_image", "files.download_url", "pricing.endpoint_price"):
            for operation in OPERATIONS:
                with self.subTest(path=path, operation=operation):
                    verdict = evaluate(registry(), request([field(path, ALPHA)], operation))
                    self.assertFalse(verdict.allowed)
                    self.assertEqual(verdict.reasons, ("field[0]:no_decision",))

    def test_one_unauthorized_field_denies_the_whole_request(self):
        verdict = evaluate(registry(), request([field("identity.name", ALPHA),
                                                field("pricing.endpoint_price", ALPHA)]))
        self.assertFalse(verdict.allowed)
        self.assertEqual(verdict.decision_refs, ())

    def test_field_exclusion_is_independent_of_the_grant(self):
        reg = registry()
        self.assertEqual(evaluate(reg, request([field("identity.release_date", ALPHA)])).reasons,
                         ("field[0]:field_excluded",))
        self.assertTrue(evaluate(reg, request([field("identity.release_date", ALPHA)], "retrieve")).allowed)


class MixedSourceTests(unittest.TestCase):
    def test_single_cleared_source_is_allowed(self):
        self.assertTrue(evaluate(registry(), request([field("spec.memory_gib", ALPHA)])).allowed)

    def test_public_availability_never_clears(self):
        verdict = evaluate(registry(), request([field("spec.memory_gib", BETA)]))
        self.assertEqual(verdict.reasons, ("field[0]:basis_cannot_clear",))

    def test_upstream_code_license_never_clears(self):
        reg = registry()
        decision(reg, "alpha-spec")["basis"] = "upstream_code_license"
        verdict = evaluate(reg, request([field("spec.memory_gib", ALPHA)]))
        self.assertEqual(verdict.reasons, ("field[0]:basis_cannot_clear",))

    def test_one_permissive_source_never_clears_a_mixed_source_field(self):
        for other, code in ((BETA, "basis_cannot_clear"), (GAMMA, "operation_conditional"),
                            (UNREGISTERED, "no_decision")):
            with self.subTest(other=other["source_id"]):
                verdict = evaluate(registry(), request([field("spec.memory_gib", ALPHA, other)]))
                self.assertFalse(verdict.allowed)
                self.assertEqual(verdict.reasons, ("field[0]:" + code,))

    def test_field_without_source_provenance_is_denied(self):
        verdict = evaluate(registry(), request([field("identity.name")]))
        self.assertEqual(verdict.reasons, ("field[0]:no_source_provenance",))


class DecisionStateTests(unittest.TestCase):
    def test_missing_decision(self):
        reg = registry()
        reg["decisions"] = []
        self.assertEqual(evaluate(reg, request([field("identity.name", ALPHA)])).reasons,
                         ("field[0]:no_decision",))

    def test_wrong_product(self):
        verdict = evaluate(registry(), request([field("identity.name", ALPHA)],
                                               product=SYN + "product:other-product"))
        self.assertEqual(verdict.reasons, ("field[0]:wrong_product",))

    def test_expired_and_not_yet_effective(self):
        reg = registry()
        self.assertEqual(evaluate(reg, request([field("identity.name", ALPHA)],
                                               as_of="2027-10-01T00:00:00Z")).reasons, ("field[0]:expired",))
        self.assertEqual(evaluate(reg, request([field("identity.name", ALPHA)],
                                               as_of="2026-09-30T23:59:59Z")).reasons,
                         ("field[0]:not_yet_effective",))

    def test_superseded_or_withdrawn_only_is_denied(self):
        for status in ("withdrawn", "superseded"):
            with self.subTest(status=status):
                reg = registry()
                decision(reg, "alpha-identity", 2)["status"] = status
                verdict = evaluate(reg, request([field("identity.name", ALPHA)]))
                self.assertEqual(verdict.reasons, ("field[0]:no_active_decision",))

    def test_conflicting_active_decisions_are_denied_even_if_both_permit(self):
        reg = registry()
        extra = deepcopy(decision(reg, "alpha-identity", 2))
        extra["id"] = SYN + "decision:alpha-identity-copy"
        extra.pop("supersedes")
        reg["decisions"].append(extra)
        verdict = evaluate(reg, request([field("identity.name", ALPHA)]))
        self.assertEqual(verdict.reasons, ("field[0]:conflicting_decisions",))


class SupersessionTests(unittest.TestCase):
    def assert_invalid(self, reg):
        self.assertTrue(registry_errors(reg))
        for operation in OPERATIONS:
            verdict = evaluate(reg, request([field("identity.name", ALPHA)], operation))
            self.assertEqual(verdict.reasons, ("registry_invalid",), operation)

    def test_link_to_missing_decision_is_invalid(self):
        reg = registry()
        decision(reg, "alpha-identity", 2)["supersedes"]["id"] = SYN + "decision:no-such-decision"
        self.assert_invalid(reg)

    def test_link_to_missing_revision_is_invalid(self):
        reg = registry()
        decision(reg, "alpha-identity", 2)["supersedes"]["revision"] = 9
        self.assert_invalid(reg)

    def test_link_to_same_or_higher_revision_is_invalid(self):
        for target in (2, 3):
            with self.subTest(target=target):
                reg = registry()
                decision(reg, "alpha-identity", 2)["supersedes"]["revision"] = target
                if target == 3:
                    extra = deepcopy(decision(reg, "alpha-identity", 1))
                    extra["revision"] = 3
                    reg["decisions"].append(extra)
                self.assert_invalid(reg)

    def test_superseded_revision_must_have_status_superseded(self):
        for status in ("active", "withdrawn"):
            with self.subTest(status=status):
                reg = registry()
                decision(reg, "alpha-identity", 1)["status"] = status
                self.assert_invalid(reg)

    def test_two_active_revisions_of_one_decision_are_invalid(self):
        reg = registry()
        extra = deepcopy(decision(reg, "alpha-identity", 2))
        extra["revision"] = 3
        extra["supersedes"]["revision"] = 2
        reg["decisions"].append(extra)
        self.assert_invalid(reg)
        decision(reg, "alpha-identity", 2)["status"] = "superseded"
        self.assertEqual(registry_errors(reg), [])

    def test_later_revision_must_link_to_the_one_before_it(self):
        # Without the link, revision 1 could be active again next to a withdrawn revision 2.
        for first, second in (("active", "withdrawn"), ("active", "superseded"), ("superseded", "active")):
            with self.subTest(first=first, second=second):
                reg = registry()
                decision(reg, "alpha-identity", 1)["status"] = first
                decision(reg, "alpha-identity", 2)["status"] = second
                decision(reg, "alpha-identity", 2).pop("supersedes")
                self.assert_invalid(reg)

    def test_restoring_earlier_terms_takes_a_new_revision(self):
        reg = registry()
        restored = deepcopy(decision(reg, "alpha-identity", 1))
        restored.update(revision=3, status="active", supersedes={"id": restored["id"], "revision": 1})
        decision(reg, "alpha-identity", 2)["status"] = "superseded"
        reg["decisions"].insert(0, restored)
        self.assert_invalid(reg)  # skips revision 2
        restored["supersedes"]["revision"] = 2
        self.assertEqual(registry_errors(reg), [])
        verdict = evaluate(reg, request([field("identity.name", ALPHA)]))
        self.assertEqual(verdict.decision_refs, ((restored["id"], 3),))

    def test_revision_must_be_written_as_an_integer(self):
        reg = registry()
        decision(reg, "alpha-identity", 2)["revision"] = 2.0
        self.assert_invalid(reg)

    def test_conditional_grant_is_denied_until_enforced(self):
        verdict = evaluate(registry(), request([field("spec.memory_gib", GAMMA)]))
        self.assertEqual(verdict.reasons, ("field[0]:operation_conditional",))

    def test_permit_that_carries_conditions_is_denied_until_enforced(self):
        reg = registry()
        entry = decision(reg, "gamma-conditional")["operations"][3]
        self.assertEqual(entry["operation"], "commercial_display")
        entry["decision"] = "permit"
        verdict = evaluate(reg, request([field("spec.memory_gib", GAMMA)]))
        self.assertEqual(verdict.reasons, ("field[0]:conditions_not_enforceable",))


class ExclusionTests(unittest.TestCase):
    def test_gpus_io_is_excluded_for_every_operation_even_with_a_permit(self):
        reg = registry()
        grant = deepcopy(decision(reg, "alpha-identity", 2))
        grant["id"] = SYN + "decision:attempted-gpus-io-grant"
        grant["source"]["source_id"] = "urn:pya:source:gpus-io"
        grant["exclusions"] = []
        for entry in grant["operations"]:
            entry.update(decision="permit", condition_ids=[], notice_ids=[])
        reg["decisions"].append(grant)
        self.assertEqual(registry_errors(reg), [])
        source = {"source_id": "urn:pya:source:gpus-io", "material_id": ALPHA["material_id"]}
        for operation in OPERATIONS:
            with self.subTest(operation=operation):
                verdict = evaluate(reg, request([field("identity.name", source)], operation))
                self.assertEqual(verdict.reasons, ("field[0]:source_excluded_built_in",))

    def test_gpus_io_with_trailing_newline_cannot_bypass_the_exclusion(self):
        padded = "urn:pya:source:gpus-io\n"
        reg = registry()
        grant = deepcopy(decision(reg, "alpha-identity", 2))
        grant["id"] = SYN + "decision:attempted-gpus-io-grant"
        grant["source"]["source_id"] = padded
        grant["exclusions"] = []
        for entry in grant["operations"]:
            entry.update(decision="permit", condition_ids=[], notice_ids=[])
        reg["decisions"].append(grant)
        self.assertEqual(registry_errors(reg), ["registry does not match schemas/source-use-decision.schema.json"])
        source = {"source_id": padded, "material_id": ALPHA["material_id"]}
        verdict = evaluate(reg, request([field("identity.name", source)], "retrieve"))
        self.assertEqual(verdict.reasons, ("registry_invalid",))
        verdict = evaluate(registry(), request([field("identity.name", source)], "retrieve"))
        self.assertEqual(verdict.reasons, ("request_text_invalid",))

    def test_registry_standing_exclusion(self):
        source = {"source_id": SYN + "source:fictional-excluded", "material_id": SYN + "material:any"}
        verdict = evaluate(registry(), request([field("identity.name", source)], "retrieve"))
        self.assertEqual(verdict.reasons, ("field[0]:source_excluded_standing",))


class ProductionBoundaryTests(unittest.TestCase):
    def test_synthetic_registry_never_satisfies_production(self):
        verdict = evaluate(registry(), request([field("identity.name", ALPHA)], production=True))
        self.assertEqual(verdict.reasons, ("synthetic_registry_in_production",))

    def test_synthetic_decision_never_satisfies_production(self):
        for forged_flag in (True, False):
            with self.subTest(decision_synthetic_flag=forged_flag):
                reg = registry()
                reg["synthetic"] = False
                reg["registry_id"] = "urn:pya:registry:prod-forged"
                decision(reg, "alpha-identity", 2)["synthetic"] = forged_flag
                verdict = evaluate(reg, request([field("identity.name", ALPHA)], production=True))
                self.assertEqual(verdict.reasons, ("field[0]:synthetic_decision_in_production",))

    def test_synthetic_registry_id_with_forged_flag_rejects_non_synthetic_decisions(self):
        reg = registry()
        self.assertTrue(reg["registry_id"].startswith(SYN))
        reg["synthetic"] = False
        for item in reg["decisions"]:
            item["synthetic"] = False
        self.assertIn("synthetic registry holds a decision not marked synthetic", registry_errors(reg))
        verdict = evaluate(reg, request([field("identity.name", ALPHA)], production=True))
        self.assertFalse(verdict.allowed)

    def test_synthetic_urn_prefixes_in_forged_production_inputs_are_denied(self):
        reg = registry()
        reg["synthetic"] = False
        verdict = evaluate(reg, request([field("identity.name", ALPHA)], production=True))
        self.assertEqual(verdict.reasons, ("synthetic_registry_in_production",))

        for field_mut in (
            lambda d: d.update(product_id=SYN + "product:alpha"),
            lambda d: d["source"].update(source_id=SYN + "source:alpha"),
            lambda d: d["source"].update(material_ids=[SYN + "material:alpha"]),
        ):
            reg = registry()
            reg["synthetic"] = False
            reg["registry_id"] = "urn:pya:registry:prod-forged"
            d = decision(reg, "alpha-identity", 2)
            d["synthetic"] = False
            d["id"] = "urn:pya:decision:forged"
            d["product_id"] = "urn:pya:product:prod"
            d["source"]["source_id"] = "urn:pya:source:prod"
            d["source"]["material_ids"] = ["urn:pya:material:prod"]
            field_mut(d)
            req = request([field("identity.name", {"source_id": d["source"]["source_id"],
                                                    "material_id": d["source"]["material_ids"][0]})],
                          production=True)
            req["product_id"] = d["product_id"]
            self.assertEqual(evaluate(reg, req).reasons, ("field[0]:synthetic_decision_in_production",))

    def test_production_is_denied_when_nothing_is_marked_synthetic(self):
        reg = registry()
        reg.update(synthetic=False, registry_id="urn:pya:registry:prod-forged")
        d = decision(reg, "alpha-identity", 2)
        d.update(synthetic=False, id="urn:pya:decision:forged", product_id="urn:pya:product:prod")
        d["source"].update(source_id="urn:pya:source:prod", material_ids=["urn:pya:material:prod"])
        fields = [field("identity.name", {"source_id": "urn:pya:source:prod",
                                          "material_id": "urn:pya:material:prod"})]
        # First with the terms, authority and recorder of the fixture, then without them.
        for fixture_authority in (True, False):
            with self.subTest(fixture_authority=fixture_authority):
                if not fixture_authority:
                    d["source"]["terms_ref"] = "https://vendor.example/terms"
                    d["authority"].update(authority_ref="https://vendor.example/permission",
                                          recorded_by="urn:pya:recorder:forged")
                self.assertTrue(evaluate(reg, request(fields, product=d["product_id"])).allowed)
                verdict = evaluate(reg, request(fields, product=d["product_id"], production=True))
                self.assertEqual(verdict.reasons, ("production_not_supported",))
                self.assertEqual((verdict.allowed, verdict.decision_refs), (False, ()))


class InvalidInputTests(unittest.TestCase):
    SENTINEL = "untrusted.caller_text_sentinel"

    def assert_denied_without_echo(self, reg, req):
        verdict = evaluate(reg, req)
        self.assertFalse(verdict.allowed)
        self.assertTrue(verdict.reasons)
        self.assertNotIn(self.SENTINEL, " ".join(verdict.reasons))
        return verdict

    def test_invalid_requests(self):
        good = request([field("identity.name", ALPHA)])
        cases = {
            "unknown operation": dict(good, operation="display"),
            "empty fields": dict(good, fields=[]),
            "duplicate path": dict(good, fields=[field("identity.name", ALPHA)] * 2),
            "extra key": dict(good, note=self.SENTINEL),
            "naive time": dict(good, as_of="2026-12-01T00:00:00"),
            "non-bool production": dict(good, production="false"),
            "extra source key": dict(good, fields=[{"path": self.SENTINEL,
                                                    "sources": [dict(ALPHA, url=self.SENTINEL)]}]),
            "not a dict": [good],
        }
        for name, req in cases.items():
            with self.subTest(case=name):
                self.assert_denied_without_echo(registry(), req)

    def test_request_text_with_control_or_edge_whitespace_is_rejected(self):
        for bad in ("\n", "\r", "\t", " ", "\x00", "\u200b", "\u2028"):
            for where in ("prefix", "suffix"):
                def pad(value):
                    return bad + value if where == "prefix" else value + bad
                cases = {
                    "source_id": [field("identity.name", dict(ALPHA, source_id=pad(ALPHA["source_id"])))],
                    "material_id": [field("identity.name", dict(ALPHA, material_id=pad(ALPHA["material_id"])))],
                    "path": [field(pad("identity.name"), ALPHA)],
                }
                for name, fields in cases.items():
                    with self.subTest(char=repr(bad), where=where, key=name):
                        verdict = self.assert_denied_without_echo(registry(), request(fields))
                        self.assertEqual(verdict.reasons, ("request_text_invalid",))

    def test_as_of_must_be_strict_utc(self):
        for as_of in ("2026-12-01T00:00:00Z\n", "2026-12-01T00:00:00.5Z", "2026-12-01 00:00:00Z",
                      "2026-12-01T00:00Z", "20261201T000000Z", "2026-12-01T00:00:00+00:00Z",
                      "２026-12-01T00:00:00Z"):
            with self.subTest(as_of=as_of):
                verdict = self.assert_denied_without_echo(registry(), request([field("identity.name", ALPHA)],
                                                                              as_of=as_of))
                self.assertEqual(verdict.reasons, ("request_time_invalid",))

    def test_unknown_field_path_is_not_echoed(self):
        verdict = self.assert_denied_without_echo(registry(), request([field(self.SENTINEL, ALPHA)]))
        self.assertEqual(verdict.reasons, ("field[0]:no_decision",))

    def test_invalid_registries_deny_everything(self):
        def extra_key(reg):
            reg["decisions"][1]["grants_everything"] = True

        def duplicate(reg):
            reg["decisions"].append(deepcopy(reg["decisions"][1]))

        def wildcard(reg):
            reg["decisions"][1]["field_paths"] = ["*"]

        def plain_http(reg):
            reg["decisions"][1]["source"]["terms_ref"] = "http://example.invalid/terms"

        def unknown_notice(reg):
            reg["decisions"][1]["operations"][3]["notice_ids"] = ["n-missing"]

        def nan(reg):
            reg["decisions"][1]["revision"] = float("nan")

        def unmarked(reg):
            reg["decisions"][1]["synthetic"] = False
            reg["decisions"][1]["id"] = "urn:pya:decision:alpha-identity"

        def reversed_expiry(reg):
            reg["decisions"][1]["expiry"]["expires_at"] = "2026-01-01T00:00:00Z"

        def newline_registry_id(reg):
            reg["registry_id"] += "\n"

        def newline_local_id(reg):
            reg["decisions"][1]["exclusions"][0]["id"] += "\n"

        def newline_field_path(reg):
            reg["decisions"][1]["field_paths"][0] += "\n"

        def newline_timestamp(reg):
            reg["decisions"][1]["effective_from"] += "\n"

        for mutate in (extra_key, duplicate, wildcard, plain_http, unknown_notice, nan, unmarked,
                       reversed_expiry, newline_registry_id, newline_local_id, newline_field_path,
                       newline_timestamp):
            with self.subTest(mutation=mutate.__name__):
                reg = registry()
                mutate(reg)
                verdict = self.assert_denied_without_echo(reg, request([field("identity.name", ALPHA)]))
                self.assertIn(verdict.reasons, (("registry_invalid",), ("input_not_plain_json",)))

    def test_references_must_be_https_urls_with_a_host_name(self):
        places = {
            "terms": lambda reg, url: decision(reg, "alpha-identity", 2)["source"].update(terms_ref=url),
            "authority": lambda reg, url: decision(reg, "alpha-identity", 2)["authority"].update(authority_ref=url),
            "exclusion": lambda reg, url: reg["standing_exclusions"][0].update(authority_ref=url),
        }
        good = ("https://vendor.example", "https://vendor.example?id=1", "https://legal_docs.vendor.example/#/terms",
                "https://vendor.example/legal/terms-of-use.html?lang=en&v=2#section-3",
                "https://xn--bcher-kva.example:65535/a%20b/(c);d=~e")
        bad = ("https://", "https:///terms", "https://?id=1", "https://:443/", "https://user:pass@vendor.example/",
               "https://vendor.example:port/", "https://vendor.example:65536/", "https://vendor..example/",
               "https://-vendor.example/", "https://vendor.example/a b", "https://vendor.example/%zz",
               "https://vendor.example/{id}", "https://vendor.example/\n", "https://vendor.example/\u200b")
        for name, put in places.items():
            for urls, valid in ((good, True), (bad, False)):
                for url in urls:
                    with self.subTest(place=name, url=url):
                        reg = registry()
                        put(reg, url)
                        self.assertIs(registry_errors(reg) == [], valid)

    def test_schema_lists_exactly_the_distinct_operations(self):
        schema = load_schema()
        self.assertEqual(tuple(schema["$defs"]["operation"]["enum"]), OPERATIONS)
        Draft202012Validator.check_schema(schema)


class ExampleValidatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("cp0301_validate_examples",
                                                      ROOT / "scripts" / "validate_examples.py")
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def run_on_copy(self, mutate):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "examples", root / "examples")
            shutil.copytree(ROOT / "schemas/v0.1", root / "schemas/v0.1")
            shutil.copy2(ROOT / "schemas/research-handoff.schema.json", root / "schemas")
            path = root / "examples" / "synthetic" / "source-decisions.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            mutate(data)
            path.write_text(json.dumps(data), encoding="utf-8")
            return self.module.validate(root)

    def test_checked_in_fixture_passes(self):
        self.assertEqual(self.run_on_copy(lambda data: None), [])

    def test_fixture_must_stay_synthetic(self):
        def real_registry(data):
            data["synthetic"] = False

        def real_source(data):
            data["decisions"][1]["source"]["source_id"] = "urn:pya:source:real-looking"

        def real_url(data):
            data["decisions"][1]["source"]["terms_ref"] = "https://vendor.test/terms"

        for mutate in (real_registry, real_source, real_url):
            with self.subTest(mutation=mutate.__name__):
                errors = self.run_on_copy(mutate)
                self.assertTrue(any("source-decisions.json" in e for e in errors), errors)

    def test_fixture_must_pass_the_registry_checks_of_the_evaluator(self):
        def missing_predecessor(data):
            del data["decisions"][0]

        def missing_link(data):
            del data["decisions"][1]["supersedes"]

        def impossible_effective_date(data):
            data["decisions"][1]["effective_from"] = "2026-02-30T00:00:00Z"

        for mutate, message in (
            (missing_predecessor, "supersedes refers to an unknown decision revision"),
            (missing_link, "revision does not supersede the one before it"),
            (impossible_effective_date, "invalid timestamp"),
        ):
            with self.subTest(mutation=mutate.__name__):
                self.assertEqual(self.run_on_copy(mutate), ["synthetic/source-decisions.json: " + message])


if __name__ == "__main__":
    unittest.main()
