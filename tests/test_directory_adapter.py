"""Directory-record link adapter: coverage, fail-closed vocabulary and quarantine behavior.

Unit tests use fictional records and a crosswalk copy pinned to fictional schema
bytes. ``PYA_DIRECTORY_CHECKOUTS`` (``name=path,...`` for research, datasets,
applications and papers checkouts containing the pinned commits) enables the
real-input checks; they read git objects only and are skipped otherwise.
"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from directory import DirectoryLinkError, assert_kind, link_record, load_crosswalk, map_term  # noqa: E402

SCHEMA = b'{"synthetic": "fictional schema bytes for unit tests"}'
CROSSWALK = load_crosswalk()
DATASET_CATEGORIES = ["Training Corpus", "Fine-tuning & Instruction", "Evaluation Benchmark",
                      "Retrieval & Embedding Corpus", "Safety & Red-team", "Synthetic", "Domain/Specialized"]
DATASET_MODALITIES = ["Text", "Code", "Image", "Video", "Speech & Audio", "Multimodal", "Time Series",
                      "Tabular", "Geospatial", "Robotics", "Scientific", "Graph & Structured"]
AGENT_ROLES = ["vendor_platform", "sdk_framework", "managed_runtime", "hosted_tool", "session_store",
               "telemetry_service", "model_offering"]
APP_ENTITY_TYPES = ["application_product", "product_family", "application_release", "application_offering",
                    "application_feature", "integration", "model", "vendor"]


def fictional_crosswalk():
    crosswalk = deepcopy(CROSSWALK)
    for source in crosswalk["sources"].values():
        for schema in source["schemas"]:
            schema["sha256"] = hashlib.sha256(SCHEMA).hexdigest()
    return crosswalk


def dataset(**changes):
    record = {
        "schema_version": "0.1.0", "record_id": "dataset.fictional", "kind": "dataset",
        "title": "Fictional corpus", "synthetic": True, "modalities": ["Text"],
        "category": "Training Corpus", "relationships": [],
        "rights": {"access_classification": "Not Assessed"},
        "sources": [{"source_id": "s", "url": "https://example.invalid/d", "role": "publisher_page",
                     "accessed_on": "2026-01-01"}],
        "publication_state": "published",
    }
    record.update(changes)
    return record


def platform(*elements):
    return {"schema_version": "cloud-agents-agent-platform-draft-0.0.1", "record_id": "agent_platform.fictional",
            "synthetic": True, "elements": list(elements)}


def element(eid, role, status="evidenced", ref=None, **extra):
    return {"element_id": eid, "role": role, "status": status, "research_catalog_ref": ref,
            "evidence": [{"basis": "research_register", "register_id": "A1",
                          "source_uri": "https://example.invalid/e"}] if status == "evidenced" else [], **extra}


def claim(cid, field, value, status="known", fact_type="capability", subject="app:fictional", **extra):
    return {"id": cid, "field": field, "value": value, "value_status": status, "fact_type": fact_type,
            "evidence_grade": "vendor_claim", "subject": {"id": subject}, **extra}


def application(claims=(), entities=(), relationships=(), sources=None):
    return {
        "schema_version": "0.1.0", "record_id": "app:fictional", "entity_type": "application_product",
        "synthetic": True, "identity": {"canonical_url": "https://example.invalid/app"},
        "entities": list(entities), "claims": list(claims), "relationships": list(relationships),
        "sources": sources if sources is not None else [
            {"id": "s1", "url": "https://example.invalid/up", "state": "active", "accessed_on": "2026-01-01"},
            {"id": "s2", "url": "https://example.invalid/gone", "state": "unavailable", "accessed_on": "2026-01-01"}],
        "publication": {"state": "published"},
    }


class CrosswalkCoverageTests(unittest.TestCase):
    def test_crosswalk_matches_schema_and_frozen_kind_set(self):
        schema = json.loads((ROOT / "schemas/directory-crosswalk.schema.json").read_text())
        errors = list(Draft202012Validator(schema).iter_errors(CROSSWALK))
        self.assertEqual(errors, [])
        kinds = set(CROSSWALK["builder_registry"]["kinds"])
        self.assertEqual(len(kinds), 29)
        for rule in CROSSWALK["kind_links"]:
            self.assertLessEqual(set(rule["builder_kinds"]), kinds, rule["id"])
            self.assertIn(rule["source"], CROSSWALK["sources"], rule["id"])
        self.assertLessEqual(set(CROSSWALK["builder_registry"]["required_spec_fields"]), kinds)
        research = CROSSWALK["research_path_kinds"]["paths"].values()
        self.assertEqual({k for ks in research for k in ks}, kinds,
                         "every frozen kind has a research document for paper context")

    def test_every_published_source_term_has_an_explicit_rule(self):
        selectors = [r["selector"] for r in CROSSWALK["kind_links"]]
        for category in DATASET_CATEGORIES:
            self.assertIn({"kind": "dataset", "category": category}, selectors)
        for entity_type in APP_ENTITY_TYPES:
            self.assertIn({"entity_type": entity_type}, selectors)
        for role in AGENT_ROLES:
            self.assertIn({"role": role}, selectors)
        terms = {name: {r["from"] for r in v["rules"]} for name, v in CROSSWALK["vocabularies"].items()}
        self.assertEqual(terms["modality"], set(DATASET_MODALITIES))
        self.assertEqual(terms["value_status"],
                         {"known", "unknown", "not_disclosed", "not_applicable", "disputed", "unsupported"})
        self.assertLessEqual({"derived_from", "subset_of", "superseded_by", "translated_from", "mirrors",
                              "evaluates_with", "renamed_from", "replaces", "replaced_by", "fork_of",
                              "member_of", "sold_by", "integrates_with", "uses_model",
                              "discontinued_successor"}, terms["relation"])

    def test_only_exact_rules_apply(self):
        self.assertEqual(map_term(CROSSWALK, "modality", "Text")["applied"], "text")
        for term in ["Speech & Audio", "Tabular", "Multimodal", "Code", "text", "TEXT"]:
            with self.subTest(term=term):
                result = map_term(CROSSWALK, "modality", term)
                self.assertIsNone(result["applied"])
                self.assertIn("reason", result)
        self.assertEqual(map_term(CROSSWALK, "modality", "Speech & Audio")["proposed"], "audio")
        conflict = map_term(CROSSWALK, "value_status", "unsupported")
        self.assertEqual((conflict["applied"], conflict["match"]), (None, "conflict"))
        self.assertEqual(map_term(CROSSWALK, "relation", "superseded_by")["applied"], "supersedes")


RELATION_CASES = (
    ("datasets", {"predicate": "superseded_by", "object": "dataset:new", "source_id": "source:one"},
     ("dataset:new", "supersedes", "dataset:old")),
    ("datasets", {"predicate": "derived_from", "object": "dataset:new", "source_id": "source:two"},
     ("dataset:old", "derived_from", "dataset:new")),
    ("datasets", {"predicate": "subset_of", "object": "dataset:new", "source_id": "source:three"}, None),
    ("applications", {"relation": "replaced_by", "target_id": "app:new",
                      "target_entity_type": "application_product", "claim_ids": ["claim:one"]},
     ("app:new", "supersedes", "app:old")),
    ("applications", {"relation": "replaces", "target_id": "app:new",
                      "target_entity_type": "application_product", "claim_ids": ["claim:two"]},
     ("app:old", "supersedes", "app:new")),
    ("applications", {"relation": "integrates_with", "target_id": "integration:new",
                      "target_entity_type": "integration", "claim_ids": ["claim:three"]}, None),
)


class LinkReportTests(unittest.TestCase):
    def setUp(self):
        self.crosswalk = fictional_crosswalk()

    def link(self, record, source="datasets", schema=SCHEMA):
        return link_record(record, source, schema, crosswalk=self.crosswalk)

    def test_applied_relation_preserves_direction_for_both_producers(self):
        for source, relationship, expected in RELATION_CASES:
            predicate = relationship.get("predicate", relationship.get("relation"))
            with self.subTest(source=source, predicate=predicate):
                if source == "datasets":
                    record = dataset(record_id="dataset:old", relationships=[relationship])
                else:
                    record = application(relationships=[relationship])
                    record["record_id"] = "app:old"
                relation = self.link(record, source)["relations"][0]
                target = relationship.get("object", relationship.get("target_id"))
                self.assertEqual(relation["raw_edge"], {
                    "subject": record["record_id"], "predicate": predicate, "object": target})
                edge = relation.get("applied_edge")
                actual = (edge["subject"], edge["predicate"], edge["object"]) if edge else None
                self.assertEqual(actual, expected)
                if source == "datasets":
                    self.assertEqual(relation["source_id"], relationship["source_id"])
                    self.assertNotIn("claim_ids", relation)
                    self.assertNotIn("target_entity_type", relation)
                else:
                    self.assertEqual(relation["claim_ids"], relationship["claim_ids"])
                    self.assertEqual(relation["target_entity_type"], relationship["target_entity_type"])
                    self.assertNotIn("source_id", relation)

    def test_same_dataset_edge_keeps_each_original_source_reference(self):
        relationships = [
            {"predicate": "derived_from", "object": "dataset:new", "source_id": "source:first"},
            {"predicate": "derived_from", "object": "dataset:new", "source_id": "source:second"},
        ]
        relations = self.link(dataset(record_id="dataset:old", relationships=relationships))["relations"]
        self.assertEqual([relation["source_id"] for relation in relations], ["source:first", "source:second"])
        self.assertEqual(relations[0]["raw_edge"], relations[1]["raw_edge"])
        self.assertEqual(relations[0]["applied_edge"], relations[1]["applied_edge"])

    def test_same_application_edge_keeps_each_original_claim_reference(self):
        relationships = [
            {"relation": "replaced_by", "target_id": "app:new",
             "target_entity_type": "application_product", "claim_ids": ["claim:first"]},
            {"relation": "replaced_by", "target_id": "app:new",
             "target_entity_type": "application_release", "claim_ids": ["claim:second"]},
        ]
        relations = self.link(application(relationships=relationships), "applications")["relations"]
        self.assertEqual([relation["claim_ids"] for relation in relations],
                         [["claim:first"], ["claim:second"]])
        self.assertEqual([relation["target_entity_type"] for relation in relations],
                         ["application_product", "application_release"])
        self.assertEqual(relations[0]["raw_edge"], relations[1]["raw_edge"])
        self.assertEqual(relations[0]["applied_edge"], relations[1]["applied_edge"])

    def test_malformed_claim_ids_do_not_turn_into_new_references(self):
        for malformed in ("claim:first", {"claim:first": True}):
            with self.subTest(malformed=malformed):
                record = application(relationships=[{
                    "relation": "replaced_by", "target_id": "app:new",
                    "target_entity_type": "application_product", "claim_ids": malformed}])
                report = self.link(record, "applications")
                self.assertEqual(report["status"], "quarantined")
                self.assertNotIn("relations", report)

    def test_legacy_relationship_without_evidence_does_not_fabricate_references(self):
        dataset_relation = self.link(dataset(relationships=[
            {"predicate": "derived_from", "object": "dataset:new"}]))["relations"][0]
        application_relation = self.link(application(relationships=[
            {"relation": "replaces", "target_id": "app:new"}]), "applications")["relations"][0]
        self.assertNotIn("source_id", dataset_relation)
        self.assertNotIn("claim_ids", application_relation)
        self.assertNotIn("target_entity_type", application_relation)

    def test_dataset_categories_resolve_to_explicit_statuses(self):
        expected = {"Training Corpus": ("candidate", ["training_dataset"]),
                    "Evaluation Benchmark": ("ambiguous", ["evaluation_suite", "training_dataset"]),
                    "Retrieval & Embedding Corpus": ("ambiguous", ["data_source", "knowledge_base"]),
                    "Synthetic": ("undetermined", [])}
        for category, (status, kinds) in expected.items():
            with self.subTest(category=category):
                report = self.link(dataset(category=category))
                self.assertEqual(report["status"], status)
                self.assertEqual(report["builder_kind_candidates"].get("dataset.fictional", []), kinds)
                self.assertIs(report["publication_eligible"], False)
        report = self.link(dataset(category="Training Corpus"))
        self.assertEqual(report["missing_required_spec_fields"],
                         {"training_dataset": ["data_source_refs", "data_classification"]})

    def test_benchmark_and_unlisted_category(self):
        report = self.link(dataset(kind="benchmark", record_id="benchmark.fictional", category="Synthetic"))
        self.assertEqual(report["builder_kind_candidates"], {"benchmark.fictional": ["evaluation_suite"]})
        report = self.link(dataset(category="Model Weights"))
        self.assertEqual(report["status"], "unmapped")
        self.assertTrue(report["issues"])

    def test_modalities_never_guess(self):
        report = self.link(dataset(modalities=["Multimodal", "Text", "Tabular", "Holograms"]))
        applied = [m["applied"] for m in report["vocabulary"]["modality"]]
        self.assertEqual(applied, [None, "text", None, None])
        self.assertEqual(report["vocabulary"]["modality"][3]["match"], "unlisted")

    def test_paper_research_kind_context_does_not_create_candidates(self):
        research = self.crosswalk["research_path_kinds"]
        path = "research/T4-agents-integrations/agent-framework.md"
        unlisted = "research/T4-agents-integrations/synthetic-paper.md"
        commit = research["verified_at_commit"]
        record = {
            "record_id": "paper.fictional", "schema_version": "0.1.0", "synthetic": True,
            "manifestation": {"canonical_url": "https://example.invalid/paper"},
            "upstream_refs": [{"repository": research["repository"], "commit": commit, "path": p}
                              for p in (path, unlisted)],
        }
        report = self.link(record, "papers")
        self.assertEqual(report["status"], "no_builder_kind")
        self.assertEqual(report["builder_kind_candidates"], {})
        self.assertEqual(report["vocabulary"]["research_kind_context"], [
            {"path": path, "commit": commit, "kinds": ["agent_framework"], "match": "listed"},
            {"path": unlisted, "commit": commit, "kinds": [], "match": "unlisted"},
        ])
        self.assertIs(report["publication_eligible"], False)
        with self.assertRaises(DirectoryLinkError):
            assert_kind(report, "agent_framework", crosswalk=self.crosswalk)

    def test_schema_drift_version_and_missing_bytes_quarantine(self):
        cases = [(dataset(), b'{"changed": true}'), (dataset(), None),
                 (dataset(schema_version="0.2.0"), SCHEMA)]
        for record, schema in cases:
            with self.subTest(schema=schema, version=record["schema_version"]):
                report = self.link(record, schema=schema)
                self.assertEqual(report["status"], "quarantined")
                self.assertEqual(report["kind_links"], [])
                with self.assertRaises(DirectoryLinkError):
                    assert_kind(report, "training_dataset", crosswalk=self.crosswalk)
        broken = dataset()
        del broken["category"]
        self.assertEqual(self.link(broken)["status"], "quarantined")

    def test_sources_without_accepted_producer_schema_are_quarantined(self):
        record = platform(element("x.sdk", "sdk_framework"))
        report = self.link(record, source="cloud-agents")
        self.assertEqual(report["status"], "quarantined")
        self.assertIn("provisional, unaccepted", report["issues"][0])
        self.crosswalk["sources"]["cloud-agents"]["producer_status"] = "no_producer_schema"
        report = link_record(record, "cloud-agents", SCHEMA, crosswalk=self.crosswalk, allow_provisional=True)
        self.assertIn("publishes no record schema", report["issues"][0])

    def test_provisional_agent_platform_preview_keeps_elements_apart(self):
        ref = {"path": "catalog/proposals/f.json", "id": "agent_framework.f", "kind": "agent_framework",
               "sha256": "0" * 64}
        record = platform(element("x.vendor", "vendor_platform"), element("x.sdk", "sdk_framework", ref=ref),
                          element("x.runtime", "managed_runtime"), element("x.hosted", "hosted_tool"),
                          element("x.model", "model_offering", status="unknown", unknown_reason="none named"))
        report = link_record(record, "cloud-agents", SCHEMA, crosswalk=self.crosswalk, allow_provisional=True)
        self.assertIs(report["provisional"], True)
        self.assertIs(report["publication_eligible"], False)
        self.assertEqual(report["status"], "no_builder_kind")
        self.assertEqual(report["subject_status"], {
            "agent_platform.fictional": "no_builder_kind", "x.vendor": "no_builder_kind",
            "x.sdk": "candidate", "x.runtime": "ambiguous", "x.hosted": "ambiguous"})
        self.assertNotIn("x.model", report["builder_kind_candidates"])
        self.assertTrue(any("x.model is unknown" in issue for issue in report["issues"]))
        self.assertEqual([r["id"] for r in report["research_catalog_refs"]], ["agent_framework.f"])
        for subject, kind in [("x.vendor", "model_provider"), ("x.model", "model"), ("x.runtime", "storage")]:
            with self.subTest(subject=subject), self.assertRaises(DirectoryLinkError):
                assert_kind(report, kind, subject=subject, crosswalk=self.crosswalk)
        ref["kind"] = "tool"
        conflict = link_record(record, "cloud-agents", SCHEMA, crosswalk=self.crosswalk, allow_provisional=True)
        self.assertEqual(conflict["subject_status"]["x.sdk"], "conflict")
        self.assertTrue(any("outside the crosswalk candidates" in issue for issue in conflict["issues"]))

    def test_provisional_conflict_keeps_evidence_and_blocks_only_its_subject(self):
        ref = {"path": "catalog/proposals/fictional.json", "id": "tool.fictional", "kind": "tool",
               "sha256": "0" * 64}
        record = platform(element("x.sdk", "sdk_framework", ref=ref),
                          element("x.store", "session_store"))
        report = link_record(record, "cloud-agents", SCHEMA, crosswalk=self.crosswalk, allow_provisional=True)
        self.assertIs(report["provisional"], True)
        self.assertIs(report["publication_eligible"], False)
        self.assertEqual(report["subject_status"]["x.sdk"], "conflict")
        self.assertEqual(report["builder_kind_candidates"]["x.sdk"], ["agent_framework"])
        self.assertEqual(report["research_catalog_refs"], [{"subject": "x.sdk", **ref}])
        with self.assertRaisesRegex(DirectoryLinkError, "conflict"):
            assert_kind(report, "agent_framework", subject="x.sdk", crosswalk=self.crosswalk)
        self.assertTrue(assert_kind(report, "memory_store", subject="x.store", crosswalk=self.crosswalk))

    def test_provisional_ref_missing_id_or_kind_is_quarantined(self):
        for bad_ref in ({"id": "tool.fictional"}, {"kind": "tool"}, "not-a-dict"):
            with self.subTest(bad_ref=bad_ref):
                record = platform(element("x.sdk", "sdk_framework", ref=bad_ref))
                report = link_record(record, "cloud-agents", SCHEMA, crosswalk=self.crosswalk, allow_provisional=True)
                self.assertEqual(report["status"], "quarantined")
                self.assertEqual(report["kind_links"], [])

    def test_application_product_has_no_kind_and_claims_derive_separate_subjects(self):
        record = application(
            claims=[claim("c1", "capability.mcp_server", ["t1"]),
                    claim("c2", "availability.paths", False, status="unsupported",
                          fact_type="availability", explicit_negative_evidence=True)],
            entities=[{"entity_type": "integration", "id": "integration:x", "url": "https://example.invalid/i"}],
            relationships=[{"relation": "replaced_by", "target_id": "app:new"},
                           {"relation": "integrates_with", "target_id": "integration:x"}])
        report = self.link(record, source="applications")
        self.assertEqual(report["status"], "no_builder_kind")
        self.assertEqual(report["builder_kind_candidates"], {
            "app:fictional#capability.mcp_server": ["mcp_server"],
            "integration:x": ["integration", "tool"]})
        self.assertEqual(report["subject_status"]["integration:x"], "ambiguous")
        with self.assertRaises(DirectoryLinkError):
            assert_kind(report, "mcp_server", crosswalk=self.crosswalk)
        self.assertTrue(assert_kind(report, "mcp_server", subject="app:fictional#capability.mcp_server",
                                    crosswalk=self.crosswalk))
        for forced in ["agent_framework", "application"]:
            with self.subTest(forced=forced), self.assertRaises(DirectoryLinkError):
                assert_kind(report, forced, crosswalk=self.crosswalk)
        self.assertEqual([(r["from"], r["applied"]) for r in report["relations"]],
                         [("replaced_by", "supersedes"), ("integrates_with", None)])
        self.assertTrue(any("c2" in issue for issue in report["issues"]))
        availability = {l["url"]: l["availability"] for l in report["links"]}
        self.assertEqual(availability, {
            "https://example.invalid/up": "recorded_available",
            "https://example.invalid/gone": "recorded_unavailable",
            "https://example.invalid/app": "not_observed",
            "https://example.invalid/i": "not_observed"})

    def test_application_mcp_candidate_requires_a_known_nonempty_claim(self):
        subject = "app:fictional#capability.mcp_server"
        cases = [(False, "known", False), ([], "known", False), (None, "unknown", False),
                 (False, "unsupported", True), (["path:fictional"], "known", True)]
        for value, status, negative in cases:
            with self.subTest(value=value, status=status, negative=negative):
                record = application(claims=[claim("claim:fictional", "capability.mcp_server", value,
                                                    status=status, explicit_negative_evidence=negative)])
                report = self.link(record, "applications")
                self.assertEqual(report["status"], "no_builder_kind")
                self.assertNotIn(subject, report["builder_kind_candidates"])
                self.assertEqual(report["vocabulary"]["value_status"][0]["from"], status)
                with self.assertRaises(DirectoryLinkError):
                    assert_kind(report, "mcp_server", subject=subject, crosswalk=self.crosswalk)

    def test_pricing_is_unknown_unless_an_exact_rule_applies(self):
        def billing(*values):
            claims = [claim(f"p{i}", "pricing.plan", value, fact_type="pricing") for i, value in enumerate(values)]
            return self.link(application(claims=claims), source="applications")["pricing"]
        none = billing()
        self.assertEqual((none["state"], none["billing_class"]["applied"]), ("no_pricing_claim", "unknown"))
        zero = billing({"amount_status": "known", "amount": "0.00", "billing_period": None})
        self.assertEqual(zero["billing_class"]["applied"], "unknown")
        self.assertEqual(zero["offers"][0]["proposed"], "free")
        monthly = billing({"amount_status": "known", "amount": "20.00", "billing_period": "month"})
        self.assertEqual(monthly["offers"][0]["match"], "unmapped")
        self.assertEqual(monthly["billing_class"]["applied"], "unknown")
        mixed = billing({"amount_status": "unknown"}, {"amount_status": "contact_sales"})
        self.assertEqual(mixed["billing_class"]["applied"], "unknown")
        self.assertIsNotNone(mixed["billing_class"]["reason"])


def _checkouts():
    value = os.environ.get("PYA_DIRECTORY_CHECKOUTS", "")
    return {k: Path(v) for k, _, v in (item.partition("=") for item in value.split(",") if "=" in item)}


@unittest.skipUnless({"research", "datasets", "applications", "papers"} <= set(_checkouts()),
                     "set PYA_DIRECTORY_CHECKOUTS to run pinned real-input checks")
class PinnedRealInputTests(unittest.TestCase):
    def show(self, name, commit, path):
        return subprocess.run(["git", "-C", str(_checkouts()[name]), "show", f"{commit}:{path}"],
                              check=True, capture_output=True).stdout

    def test_pinned_upstream_bytes_and_builder_registry(self):
        registry = CROSSWALK["builder_registry"]
        raw = self.show("research", registry["commit"], registry["path"])
        self.assertEqual(hashlib.sha256(raw).hexdigest(), registry["sha256"])
        self.assertEqual(list(json.loads(raw)["kinds"]), registry["kinds"])
        item = json.loads(self.show("research", registry["commit"],
                                    "contracts/v1/schemas/catalog-item.schema.json"))["$defs"]
        for kind, fields in registry["required_spec_fields"].items():
            self.assertEqual(item[f"spec_{kind}"]["required"], fields, kind)
        for name in ["datasets", "applications", "papers"]:
            spec = CROSSWALK["sources"][name]
            for schema in spec["schemas"]:
                with self.subTest(source=name, path=schema["path"]):
                    data = self.show(name, spec["commit"], schema["path"])
                    self.assertEqual(hashlib.sha256(data).hexdigest(), schema["sha256"])

    def test_real_records_link_without_guessing(self):
        from check_directory_links import check
        checkouts = {k: v for k, v in _checkouts().items() if k in {"datasets", "applications", "papers"}}
        reports = check(checkouts)
        by_source = {}
        for report in reports:
            by_source.setdefault(report["source"], []).append(report)
            self.assertIs(report["publication_eligible"], False)
            self.assertNotEqual(report["status"], "quarantined", report["locator"])
        self.assertTrue(all(r["status"] == "no_builder_kind" for r in by_source["papers"]))
        app = next(r for r in by_source["applications"] if r["synthetic"] is False)
        self.assertEqual(app["status"], "no_builder_kind")
        self.assertIn(["mcp_server"], app["builder_kind_candidates"].values())
        self.assertEqual(app["pricing"]["billing_class"]["applied"], "unknown")
        self.assertTrue(all(r["synthetic"] for r in by_source["datasets"]),
                        "no real dataset record is published at the pinned commit")

    def test_relationship_subobjects_validate_against_exact_pinned_schemas(self):
        dataset_spec = CROSSWALK["sources"]["datasets"]
        dataset_schema = json.loads(self.show("datasets", dataset_spec["commit"],
                                              dataset_spec["schemas"][0]["path"]))
        dataset_relationship = dataset_schema["properties"]["relationships"]["items"]
        application_spec = CROSSWALK["sources"]["applications"]
        application_schema_bytes = self.show("applications", application_spec["commit"],
                                             application_spec["schemas"][0]["path"])
        application_schema = json.loads(application_schema_bytes)
        application_relationship = application_schema["$defs"]["relationship"]

        schemas = {"datasets": dataset_relationship, "applications": application_relationship}
        for source, relationship, _ in RELATION_CASES:
            with self.subTest(source=source, relationship=relationship):
                self.assertEqual(list(Draft202012Validator(schemas[source]).iter_errors(relationship)), [])

        path = "data/applications/immaculate-sdk-agent-builder.json"
        record = json.loads(self.show("applications", application_spec["commit"], path))
        for relationship in record["relationships"]:
            self.assertEqual(list(Draft202012Validator(application_relationship).iter_errors(relationship)), [])
        report = link_record(record, "applications", application_schema_bytes, locator=path)
        self.assertEqual(report["relations"][0]["claim_ids"], record["relationships"][0]["claim_ids"])
        self.assertEqual(report["relations"][0]["target_entity_type"],
                         record["relationships"][0]["target_entity_type"])

    @unittest.skipUnless("cloud-agents" in _checkouts(), "add cloud-agents to PYA_DIRECTORY_CHECKOUTS")
    def test_provisional_agent_platform_records_quarantine_by_default(self):
        from check_directory_links import check
        checkout = {"cloud-agents": _checkouts()["cloud-agents"]}
        spec = CROSSWALK["sources"]["cloud-agents"]["schemas"][0]
        data = self.show("cloud-agents", CROSSWALK["sources"]["cloud-agents"]["commit"], spec["path"])
        self.assertEqual(hashlib.sha256(data).hexdigest(), spec["sha256"])
        default = check(checkout)
        self.assertEqual({r["status"] for r in default}, {"quarantined"})
        preview = {r["record_id"]: r for r in check(checkout, allow_provisional=True)}
        self.assertEqual(set(preview), {"agent_platform.openai-agents", "agent_platform.google-adk"})
        for report in preview.values():
            self.assertEqual(report["status"], "no_builder_kind")
            self.assertNotIn("conflict", report["subject_status"].values())
            for ref in report["research_catalog_refs"]:
                self.assertIn(ref["kind"], report["builder_kind_candidates"][ref["subject"]])
        self.assertEqual(preview["agent_platform.google-adk"]["subject_status"]["google.agent-runtime"], "ambiguous")
        self.assertEqual(preview["agent_platform.openai-agents"]["builder_kind_candidates"]["openai.agents-sdk-python"],
                         ["agent_framework"])


if __name__ == "__main__":
    unittest.main()
