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
ALLOWED_ATTRIBUTION_EMAIL = re.compile(
    r"^(?:noreply@github\.com|[A-Za-z0-9._%+-]+@users\.noreply\.github\.com)$",
    re.IGNORECASE,
)
SLA = re.compile(r"(?i)\b(?:within|in)\s+\d+\s*(?:minutes?|hours?|days?|business days?|weeks?)\b")
CLOSES_66 = re.compile(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b[:\s]*(?:\[[^\]]*#66\]|#66\b)")


def _disallowed_emails(text):
    return [m.group(0) for m in EMAIL.finditer(text) if not ALLOWED_ATTRIBUTION_EMAIL.fullmatch(m.group(0))]


class PrivacyDocumentTests(unittest.TestCase):
    def test_required_documents_exist(self):
        for path in DOCS:
            self.assertTrue(path.is_file(), f"missing {path.relative_to(ROOT)}")

    def test_no_invented_contact_address(self):
        for path in DOCS:
            text = path.read_text()
            self.assertEqual(_disallowed_emails(text), [], f"email address in {path.name}")
            self.assertNotIn("mailto:", text.lower(), f"mailto link in {path.name}")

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
        template_dir = ROOT / ".github/ISSUE_TEMPLATE"
        templates = sorted([*template_dir.glob("*.yml"), *template_dir.glob("*.yaml")])
        self.assertTrue(templates)
        for path in templates:
            if path.name == "config.yml":
                self.assertNotIn("mailto:", path.read_text())
                continue
            text = path.read_text().lower()
            for marker in ("credential", "personal", "private evidence", "exploit detail", "security.md"):
                self.assertIn(marker, text, f"{path.name} missing {marker}")

    def test_draft_does_not_close_the_issue(self):
        for path in DOCS[1:]:
            text = path.read_text()
            self.assertRegex(text, r"Refs \[CP-13\.04")
            self.assertIsNone(CLOSES_66.search(text), f"closing directive in {path.name}")

    def test_guard_patterns_cover_noreply_minutes_weeks_and_closing_directives(self):
        self.assertEqual(_disallowed_emails("Attribution: noreply@github.com and 123+dev@users.noreply.github.com"), [])
        self.assertEqual(_disallowed_emails("Contact security@example.invalid"), ["security@example.invalid"])
        self.assertIsNotNone(SLA.search("Acknowledge within 15 minutes."))
        self.assertIsNotNone(SLA.search("Resolve in 2 weeks."))
        self.assertIsNotNone(CLOSES_66.search("Refs [CP-13.04, issue #66]. Closes #66."))
        self.assertIsNotNone(CLOSES_66.search("Fixes #66"))
        self.assertIsNotNone(CLOSES_66.search("Resolves #66"))


if __name__ == "__main__":
    unittest.main()
