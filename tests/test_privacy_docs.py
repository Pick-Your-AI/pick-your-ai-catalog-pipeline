"""Offline checks of the privacy and disclosure documents (CP-13.04, partial).

These tests read repository text only. They do not check live GitHub settings
and do not show that any incident procedure was exercised.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOCS = (
    ROOT / "SECURITY.md",
    ROOT / "docs/security/privacy.md",
    ROOT / "docs/runbooks/security-incident.md",
)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SLA = re.compile(r"(?i)\b(?:within|in)\s+\d+\s*(?:hours?|days?|business days?)\b")


class PrivacyDocumentTests(unittest.TestCase):
    def test_required_documents_exist(self):
        for path in DOCS:
            self.assertTrue(path.is_file(), f"missing {path.relative_to(ROOT)}")

    def test_no_invented_contact_address(self):
        for path in DOCS:
            self.assertIsNone(EMAIL.search(path.read_text()), f"email address in {path.name}")

    def test_no_invented_response_time_promise(self):
        for path in DOCS:
            self.assertIsNone(SLA.search(path.read_text()), f"response-time promise in {path.name}")

    def test_documents_are_marked_draft_and_not_a_deployed_service(self):
        for path in DOCS[1:]:
            text = path.read_text().lower()
            self.assertIn("draft", text)
            self.assertTrue("not implemented" in text or "no service is deployed" in text
                            or "not an accepted" in text, path.name)

    def test_reporting_route_is_private_and_documents_link_each_other(self):
        security = DOCS[0].read_text()
        self.assertIn("private vulnerability reporting", security.lower())
        self.assertIn("docs/security/privacy.md", security)
        self.assertIn("docs/runbooks/security-incident.md", security)

    def test_public_issue_templates_warn_against_sensitive_content(self):
        templates = sorted((ROOT / ".github/ISSUE_TEMPLATE").glob("*.yml"))
        for path in templates:
            if path.name == "config.yml":
                self.assertNotIn("mailto:", path.read_text())
                continue
            text = path.read_text().lower()
            self.assertIn("credential", text, path.name)
            self.assertIn("personal", text, path.name)

    def test_draft_does_not_close_the_issue(self):
        for path in DOCS[1:]:
            self.assertRegex(path.read_text(), r"Refs \[CP-13\.04")


if __name__ == "__main__":
    unittest.main()
