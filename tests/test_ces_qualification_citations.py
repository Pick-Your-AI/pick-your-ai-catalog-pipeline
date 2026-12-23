"""Regression checks for durable CES 2027 source-qualification citations."""
from pathlib import Path
import re
import unittest

DOC = Path(__file__).resolve().parents[1] / "docs" / "pilots" / "ces-2027-source-qualification.md"


class CesQualificationCitationTests(unittest.TestCase):
    def setUp(self):
        self.text = DOC.read_text(encoding="utf-8")

    def test_no_mutable_pdf_page_anchors_for_historical_claims(self):
        self.assertNotRegex(self.text, r"exhibitor-list\.cfm[^)\s]*#page=")
        self.assertIn("2026-11-24 historical observations", self.text)
        self.assertIn("Replay limitation:", self.text)

    def test_durable_profiles_and_receiving_gates_preserved(self):
        for expected in (
            "exhibitor-details.cfm?exhid=0013000000k52rTAAQ",
            "exhibitor-details.cfm?exhid=0013000001KYVIBAA5",
            "https://www.cta.tech/press-releases/new-white-paper-explores-technologys-role-in-powering-the-future",
            "**No fit.**",
            "**No fit on current evidence.**",
            "issues/77",
            "issues/79",
        ):
            self.assertIn(expected, self.text)
        self.assertEqual(len(re.findall(r"\*\*No fit", self.text)), 3)


if __name__ == "__main__":
    unittest.main()
