"""Shared vocabulary proposal: the proposal document covers the crosswalk rules.

Pins the decision proposal in ``docs/contracts/shared-vocabulary-proposal.md`` to the
rule table in ``src/directory/crosswalk.json`` (PR #116) so a rule can never drift out
of the proposal silently, and pins the hand-back draft in
``docs/contracts/vocab-handback-draft.yaml`` to the Knowledge-Base #12 template shape.

Nothing here changes adapter behaviour: every non-exact rule must still report
``applied: None`` until the vocabulary is accepted. See internal-discussion #53.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from directory import load_crosswalk, map_term  # noqa: E402

CROSSWALK = load_crosswalk()
PROPOSAL = (ROOT / "docs" / "contracts" / "shared-vocabulary-proposal.md").read_text(encoding="utf-8")
HANDBACK = ROOT / "docs" / "contracts" / "vocab-handback-draft.yaml"

TERM_ID = re.compile(r"^term(\.[a-z0-9_]+){2,}$")
UPPER_CLASSES = {
    "upper.Agent", "upper.Role", "upper.Artifact", "upper.Offering",
    "upper.Configuration", "upper.Rule", "upper.Claim", "upper.Evidence",
    "upper.Measurement", "upper.Activity", "upper.Status", "upper.Document",
    "upper.Classification", "upper.Identifier", "upper.Scope", "upper.WorkItem",
}
V1_MODALITIES = {"text", "image", "audio", "video", "structured"}


def _section(text, start_marker, end_marker):
    start = text.index(start_marker)
    end = text.index(end_marker, start)
    return text[start:end]


def _rules(match):
    found = []
    for vocabulary, spec in CROSSWALK["vocabularies"].items():
        for rule in spec["rules"]:
            if rule["match"] == match:
                found.append((vocabulary, rule))
    return found


class ProposalCoverageTests(unittest.TestCase):
    def test_proposal_is_marked_not_accepted(self):
        self.assertIn("PROPOSED, not accepted", PROPOSAL)

    def test_every_proposed_rule_is_recommended_in_section_3(self):
        section3 = _section(PROPOSAL, "## 3.", "## 4.")
        proposed = _rules("proposed")
        self.assertEqual(len(proposed), 13)
        for vocabulary, rule in proposed:
            self.assertIn(rule["from"], section3,
                          f"{vocabulary} proposed rule {rule['from']!r} missing from section 3")
            self.assertIn("`" + rule["to"] + "`", section3)

    def test_every_unmapped_rule_is_referred_in_section_4(self):
        section4 = _section(PROPOSAL, "## 4.", "## 5.")
        unmapped = _rules("unmapped")
        self.assertEqual(len(unmapped), 13)
        for vocabulary, rule in unmapped:
            self.assertIn(rule["from"], section4,
                          f"{vocabulary} unmapped rule {rule['from']!r} missing from section 4")
        self.assertIn("#40", section4)
        self.assertIn("#39", section4)

    def test_conflict_and_aggregate_rules_are_named_in_section_4(self):
        section4 = _section(PROPOSAL, "## 4.", "## 5.")
        for vocabulary, rule in _rules("conflict"):
            self.assertIn(rule["from"], section4)
        for vocabulary, rule in _rules("aggregate"):
            self.assertIn(rule["from"], section4)

    def test_no_behaviour_change_for_unaccepted_rules(self):
        for vocabulary, spec in CROSSWALK["vocabularies"].items():
            for rule in spec["rules"]:
                if rule["match"] in ("exact", "exact_inverse"):
                    continue
                mapped = map_term(CROSSWALK, vocabulary, rule["from"])
                self.assertIsNone(mapped["applied"],
                                  f"{vocabulary} {rule['from']!r} must stay unapplied until accepted")

    def test_v1_modality_target_values_are_the_five_frozen_values(self):
        self.assertEqual(set(CROSSWALK["vocabularies"]["modality"]["target_values"]),
                         V1_MODALITIES)


class BuilderKindTests(unittest.TestCase):
    def test_registry_holds_exactly_29_kinds(self):
        kinds = CROSSWALK["builder_registry"]["kinds"]
        self.assertEqual(len(kinds), 29)
        self.assertEqual(len(set(kinds)), 29)
        for kind in kinds:
            self.assertRegex(kind, r"^[a-z][a-z0-9_]*$")

    def test_every_linked_kind_is_one_of_the_29(self):
        kinds = set(CROSSWALK["builder_registry"]["kinds"])
        used = set()
        for link in CROSSWALK["kind_links"]:
            for kind in link.get("builder_kinds", []):
                self.assertIn(kind, kinds, f"kind link uses {kind!r}, not one of the 29")
                used.add(kind)
        self.assertEqual(len(used), 13)


class HandbackDraftTests(unittest.TestCase):
    def _load_handback(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML is not installed in this environment")
        return yaml.safe_load(HANDBACK.read_text(encoding="utf-8"))

    def test_handback_is_a_draft_with_the_five_issue_links(self):
        data = self._load_handback()
        self.assertEqual(data["repo"], "pick-your-ai-catalog-pipeline")
        self.assertEqual(data["handback"], "draft")
        base = "https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/"
        self.assertEqual(data["issues"], {
            "index": base + "120",
            "glossary": base + "121",
            "codeowners": base + "122",
            "dictionary": base + "123",
            "llms": base + "124",
        })

    def test_handback_index_paths_exist_in_this_repo(self):
        data = self._load_handback()
        self.assertTrue(data["index"])
        for entry in data["index"]:
            self.assertTrue((ROOT / entry["path"]).exists(),
                            f"index path {entry['path']!r} does not exist in this repo")
            self.assertTrue(entry["what"])

    def test_handback_terms_are_well_formed_and_attached_to_upper_classes(self):
        data = self._load_handback()
        self.assertTrue(data["terms"])
        seen = set()
        for term in data["terms"]:
            self.assertRegex(term["id"], TERM_ID)
            self.assertNotIn(term["id"], seen)
            seen.add(term["id"])
            self.assertIn(term["upper"], UPPER_CLASSES)
            self.assertTrue(term["definition"])
            self.assertTrue(term["label"])
            path, _, line = term["cite"].rpartition(":")
            self.assertTrue((ROOT / path).exists(), f"cite file {path!r} missing")
            self.assertTrue(line.isdigit(), f"cite {term['cite']!r} has no line number")
            for other in term.get("not_to_confuse_with", []):
                self.assertRegex(other, TERM_ID)

    def test_handback_freezes_nothing_yet_and_says_why(self):
        data = self._load_handback()
        self.assertEqual(data["freeze_request"], [])
        self.assertIn("freeze", data["notes"].lower())
        self.assertTrue(data["codeowners"])


if __name__ == "__main__":
    unittest.main()
