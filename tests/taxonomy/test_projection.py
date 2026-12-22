"""Synthetic tests for relationship and taxonomy projection checks (CP-02.04)."""
import copy
import unittest

from src.taxonomy import (TaxonomyError, facet_counts, project, relationship_errors,
                          taxonomy_errors)

U = "urn:pya:synthetic:"


def edge(**changes):
    base = {
        "schema_version": "catalog-pipeline-relationship-draft-0.1.0", "synthetic": True,
        "id": U + "rel:one", "relation": "compatible_with",
        "source_id": U + "model:a", "target_id": U + "hardware:b",
        "direction": "source_to_target", "support": "claimed",
        "evidence_refs": [U + "claim:one"], "review_ref": None,
        "version_constraint": {"status": "unknown", "source_versions": [], "target_versions": []},
        "region_constraint": {"status": "unknown", "regions": []},
    }
    base.update(changes)
    return base


def taxonomy():
    return {
        "schema_version": "catalog-pipeline-taxonomy-draft-0.1.0", "synthetic": True,
        "taxonomy_id": U + "taxonomy:one",
        "entities": [{"id": U + "e:a", "duplicate_of": None},
                     {"id": U + "e:a-copy", "duplicate_of": U + "e:a"},
                     {"id": U + "e:b", "duplicate_of": None}],
        "terms": [
            {"id": U + "term:t1", "dimension": "task", "regulated_use": False,
             "labels": {"en": "Summarize", "de": "Zusammenfassen"}},
            {"id": U + "term:s1", "dimension": "sector", "regulated_use": True,
             "labels": {"en": "Health"}},
            {"id": U + "term:g1", "dimension": "geography", "regulated_use": False,
             "labels": {"en": "Region one"}},
        ],
        "assignments": [
            {"entity_id": U + "e:a", "term_id": U + "term:t1", "basis": "generic_tag", "evidence_refs": []},
            {"entity_id": U + "e:a-copy", "term_id": U + "term:t1", "basis": "generic_tag", "evidence_refs": []},
            {"entity_id": U + "e:b", "term_id": U + "term:t1", "basis": "generic_tag", "evidence_refs": []},
        ],
    }


class RelationshipTest(unittest.TestCase):
    def test_valid_edge(self):
        self.assertEqual(relationship_errors(edge()), [])

    def test_support_rules(self):
        cases = [
            (edge(evidence_refs=[]), "evidence_required"),
            (edge(direction="unknown"), "direction_required"),
            (edge(relation="authored_by", support="observed", evidence_refs=[]), "observed_without_evidence"),
            (edge(support="reviewed"), "reviewed_without_review_ref"),
            (edge(review_ref="urn:pya:synthetic:review:x"), "review_ref_without_reviewed_support"),
            (edge(target_id=U + "model:a"), "self_relation"),
        ]
        for value, code in cases:
            self.assertIn(code, relationship_errors(value), code)

    def test_unknown_constraints_stay_unknown_and_listed_needs_values(self):
        self.assertEqual(relationship_errors(edge()), [])
        bad = edge(region_constraint={"status": "listed", "regions": []})
        self.assertIn("region_constraint_inconsistent", relationship_errors(bad))
        bad = edge(version_constraint={"status": "unknown", "source_versions": ["1.0.0"], "target_versions": []})
        self.assertIn("version_constraint_inconsistent", relationship_errors(bad))
        ok = edge(region_constraint={"status": "listed", "regions": ["DE"]})
        self.assertEqual(relationship_errors(ok), [])

    def test_duplicate_regions_are_rejected(self):
        bad = edge(region_constraint={"status": "listed", "regions": ["US", "US"]})
        self.assertEqual(relationship_errors(bad), ["relationship_schema_invalid"])

    def test_schema_rejects_unknown_relation_and_extra_field(self):
        self.assertEqual(relationship_errors(edge(relation="trusts")), ["relationship_schema_invalid"])
        self.assertEqual(relationship_errors(edge(extra=1)), ["relationship_schema_invalid"])
        self.assertEqual(relationship_errors(edge(synthetic=False)), ["relationship_schema_invalid"])


class TaxonomyTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(taxonomy_errors(taxonomy()), [])

    def test_duplicates_count_once(self):
        self.assertEqual(facet_counts(taxonomy())[U + "term:t1"], 2)
        self.assertEqual(facet_counts(taxonomy())[U + "term:g1"], 0)

    def test_generic_tag_cannot_claim_region_or_regulated_use(self):
        for term in ("term:g1", "term:s1"):
            t = taxonomy()
            t["assignments"].append({"entity_id": U + "e:b", "term_id": U + term,
                                     "basis": "generic_tag", "evidence_refs": []})
            self.assertIn("regional_or_regulated_claim_from_generic_tag", taxonomy_errors(t))
            with self.assertRaises(TaxonomyError):
                facet_counts(t)
        t = taxonomy()
        t["assignments"].append({"entity_id": U + "e:b", "term_id": U + "term:g1",
                                 "basis": "explicit_evidence", "evidence_refs": [U + "claim:r"]})
        self.assertEqual(taxonomy_errors(t), [])

    def test_explicit_basis_needs_evidence(self):
        t = taxonomy()
        t["assignments"][0].update(basis="explicit_evidence")
        self.assertIn("explicit_basis_without_evidence", taxonomy_errors(t))

    def test_reference_and_identity_errors(self):
        cases = {
            "assignment_unknown_entity": lambda t: t["assignments"][0].update(entity_id=U + "e:zzz"),
            "assignment_unknown_term": lambda t: t["assignments"][0].update(term_id=U + "term:zzz"),
            "duplicate_assignment": lambda t: t["assignments"].append(dict(t["assignments"][0])),
            "duplicate_term": lambda t: t["terms"].append(dict(t["terms"][0])),
            "duplicate_entity": lambda t: t["entities"].append(dict(t["entities"][0])),
            "duplicate_of_unknown_entity": lambda t: t["entities"][2].update(duplicate_of=U + "e:none"),
            "duplicate_cycle": lambda t: (t["entities"][0].update(duplicate_of=U + "e:a-copy")),
        }
        for code, edit in cases.items():
            t = taxonomy()
            edit(t)
            self.assertIn(code, taxonomy_errors(t), code)

    def test_dimension_must_be_one_of_five(self):
        t = taxonomy()
        t["terms"][0]["dimension"] = "mood"
        self.assertEqual(taxonomy_errors(t), ["taxonomy_schema_invalid"])

    def test_labels_change_nothing_about_ids(self):
        a = taxonomy()
        b = copy.deepcopy(a)
        b["terms"][0]["labels"] = {"en": "Condense", "fr": "Resumer"}
        self.assertEqual([r["id"] for r in project(a, "en")], [r["id"] for r in project(b, "en")])
        self.assertEqual(facet_counts(a), facet_counts(b))

    def test_missing_translation_stays_unknown(self):
        rows = {r["id"]: r for r in project(taxonomy(), "de")}
        self.assertEqual(rows[U + "term:t1"]["label"], "Zusammenfassen")
        self.assertIsNone(rows[U + "term:s1"]["label"])
        self.assertEqual(rows[U + "term:s1"]["label_status"], "unknown")

    def test_project_refuses_invalid_input(self):
        t = taxonomy()
        t["synthetic"] = False
        with self.assertRaises(TaxonomyError):
            project(t, "en")
        for bad_locale in (None, "", 123, ["en"]):
            with self.subTest(locale=bad_locale), self.assertRaises(TaxonomyError):
                project(taxonomy(), bad_locale)

    def test_trailing_newlines_are_rejected_in_schemas(self):
        for rel_edit in (
            {"id": U + "rel:one\n"},
            {"source_id": U + "model:a\n"},
            {"target_id": U + "hardware:b\n"},
            {"region_constraint": {"status": "listed", "regions": ["DE\n"]}},
        ):
            self.assertEqual(relationship_errors(edge(**rel_edit)), ["relationship_schema_invalid"])
        for mut in (
            lambda t: t.update(taxonomy_id=U + "taxonomy:one\n"),
            lambda t: t["entities"][0].update(id=U + "e:a\n"),
            lambda t: t["terms"][0].update(id=U + "term:t1\n"),
            lambda t: t["terms"][0]["labels"].__setitem__("en\n", "Summarize"),
        ):
            t = taxonomy()
            mut(t)
            self.assertEqual(taxonomy_errors(t), ["taxonomy_schema_invalid"])
            with self.assertRaises(TaxonomyError):
                facet_counts(t)
            with self.assertRaises(TaxonomyError):
                project(t, "en")

    def test_valid_translation_matching_term_slug_preserves_id_and_count(self):
        t = taxonomy()
        term_id = U + "term:daten-import"
        t["terms"][0]["id"] = term_id
        t["terms"][0]["labels"] = {"en": "Data Import", "de": "Daten Import"}
        for a in t["assignments"]:
            a["term_id"] = term_id
        self.assertEqual(taxonomy_errors(t), [])
        self.assertEqual(facet_counts(t)[term_id], 2)
        rows = {r["id"]: r for r in project(t, "de")}
        self.assertEqual(rows[term_id]["label"], "Daten Import")
        self.assertEqual(rows[term_id]["label_status"], "available")

    def test_blank_evidence_and_review_refs_are_rejected(self):
        for blank in ("", " ", "   \t", U + "claim:one\n", U + "claim:one\r", "a" * 50_000 + "\n"):
            self.assertEqual(
                relationship_errors(edge(evidence_refs=[blank])),
                ["relationship_schema_invalid"],
            )
            self.assertEqual(
                relationship_errors(edge(support="reviewed", review_ref=blank)),
                ["relationship_schema_invalid"],
            )
            t = taxonomy()
            t["assignments"].append({
                "entity_id": U + "e:b",
                "term_id": U + "term:g1",
                "basis": "explicit_evidence",
                "evidence_refs": [blank],
            })
            self.assertEqual(taxonomy_errors(t), ["taxonomy_schema_invalid"])
            with self.assertRaises(TaxonomyError):
                facet_counts(t)
            with self.assertRaises(TaxonomyError):
                project(t, "en")

    def test_blank_labels_and_version_entries_are_rejected(self):
        for blank in ("", " ", "   \t", "1.0\n", "1.0\r"):
            with self.subTest(blank=blank):
                t = taxonomy()
                t["terms"][0]["labels"]["en"] = blank
                self.assertEqual(taxonomy_errors(t), ["taxonomy_schema_invalid"])
                with self.assertRaises(TaxonomyError):
                    facet_counts(t)
                with self.assertRaises(TaxonomyError):
                    project(t, "en")

                self.assertEqual(
                    relationship_errors(edge(version_constraint={
                        "status": "listed",
                        "source_versions": [blank],
                        "target_versions": [],
                    })),
                    ["relationship_schema_invalid"],
                )
                self.assertEqual(
                    relationship_errors(edge(version_constraint={
                        "status": "listed",
                        "source_versions": [],
                        "target_versions": [blank],
                    })),
                    ["relationship_schema_invalid"],
                )


if __name__ == "__main__":
    unittest.main()
