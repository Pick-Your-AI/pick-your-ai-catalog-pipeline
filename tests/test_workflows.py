"""Offline checks of the bootstrap CI workflow text (CP-15.01, partial).

These tests read workflow files only. They do not call GitHub and do not run
any workflow. They avoid a YAML dependency, so they inspect plain lines.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
VALIDATE = WORKFLOWS / "validate.yml"
EXPECTED_COMMANDS = (
    "python scripts/validate_plan.py",
    "python scripts/validate_examples.py",
    "python scripts/render_docs.py --check",
    "python -m unittest discover -s tests -v",
)


def _permissions_block(text):
    """Return the top-level permissions lines as a dict of name -> access."""
    match = re.search(r"(?m)^permissions:[ \t]*\n((?:[ \t]+\S.*\n)+)", text)
    if match is None:
        return None
    return dict(re.findall(r"(?m)^[ \t]+([a-z-]+):[ \t]*(\S+)", match.group(1)))


class ValidationWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = VALIDATE.read_text()

    def test_permissions_are_declared_and_read_only(self):
        permissions = _permissions_block(self.text)
        self.assertIsNotNone(permissions, "validate.yml must declare top-level permissions")
        self.assertEqual(permissions, {"contents": "read"})

    def test_runs_every_deterministic_check(self):
        for command in EXPECTED_COMMANDS:
            self.assertIn("run: " + command, self.text, f"missing CI step: {command}")

    def test_no_secrets_or_live_retrieval_in_bootstrap_workflow(self):
        self.assertNotIn("secrets.", self.text)
        self.assertNotRegex(self.text, r"(?i)\b(curl|wget|scrapy|playwright|selenium)\b")
        self.assertNotRegex(self.text, r"(?i)https?://(?!github\.com)")

    def test_actions_are_pinned_to_full_commit_ids(self):
        uses = re.findall(r"(?m)^\s*-?\s*uses:\s*(\S+)", self.text)
        self.assertTrue(uses)
        for ref in uses:
            self.assertRegex(ref, r"@[0-9a-f]{40}$", f"{ref} is not pinned to a commit")

    def test_pull_requests_do_not_get_write_tokens_by_trigger(self):
        self.assertNotIn("pull_request_target", self.text)

    def test_every_workflow_declares_explicit_permissions(self):
        for path in sorted(WORKFLOWS.glob("*.yml")):
            with self.subTest(workflow=path.name):
                self.assertIsNotNone(_permissions_block(path.read_text()),
                                     f"{path.name} lacks top-level permissions")


if __name__ == "__main__":
    unittest.main()
