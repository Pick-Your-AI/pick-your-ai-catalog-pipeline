"""Verify .github/CODEOWNERS syntax, lead-maintainer scoping, and target file existence."""

from __future__ import annotations

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CODEOWNERS_PATH = REPO_ROOT / ".github/CODEOWNERS"
LEAD_TEAM = "@Pick-Your-AI/lead-maintainers-catalog-pipeline"


def parse_codeowners(text: str) -> dict[str, list[str]]:
    """Parse non-comment CODEOWNERS lines into pattern -> owners mapping."""
    rules: dict[str, list[str]] = {}
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            raise AssertionError(f"Line {lineno} must include a pattern and at least one owner: {raw_line!r}")
        pattern, owners = parts[0], parts[1:]
        for owner in owners:
            if not owner.startswith("@"):
                raise AssertionError(f"Line {lineno} invalid owner {owner!r}")
        rules[pattern] = owners
    return rules


class CodeownersTests(unittest.TestCase):
    """Checks for scoped lead-maintainer CODEOWNERS rules (#122)."""

    def test_codeowners_rules_and_targets_valid(self) -> None:
        self.assertTrue(CODEOWNERS_PATH.is_file(), ".github/CODEOWNERS must exist")
        rules = parse_codeowners(CODEOWNERS_PATH.read_text(encoding="utf-8"))

        self.assertEqual(rules.get("*"), ["@CompleteDotTech"])
        self.assertEqual(rules.get("/.brand-check.yml"), [LEAD_TEAM, "@zabyxc01"])

        for pattern in ("/INDEX.md", "/GLOSSARY.md", "/llms.txt", "/AGENTS.md", "/ROADMAP.md"):
            self.assertEqual(rules.get(pattern), [LEAD_TEAM], f"{pattern} must be owned by {LEAD_TEAM}")

        for pattern in rules:
            if pattern.startswith("/") and "*" not in pattern:
                target = REPO_ROOT / pattern.lstrip("/")
                self.assertTrue(target.exists(), f"CODEOWNERS pattern target missing: {pattern}")


if __name__ == "__main__":
    unittest.main()
