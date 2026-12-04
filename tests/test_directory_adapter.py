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


class LinkReportTests(unittest.TestCase):
    def setUp(self):
        self.crosswalk = fictional_crosswalk()

    def link(self, record, source="datasets", schema=SCHEMA):
        return link_record(record, source, schema, crosswalk=self.crosswalk)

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

    def test_sources_without_producer_schema_are_quarantined(self):
        report = self.link({"schema_version": "0.1.0", "record_id": "agent.x"}, source="cloud-agents")
        self.assertEqual(report["status"], "quarantined")
        self.assertIn("publishes no record schema", report["issues"][0])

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
        checkouts = {k: v for k, v in _checkouts().items() if k != "research"}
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


if __name__ == "__main__":
    unittest.main()
