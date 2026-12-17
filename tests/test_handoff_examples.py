"""Mandatory exact-byte research handoff fixture registration boundaries."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from scripts.validate_examples import validate


ROOT = Path(__file__).resolve().parents[1]
FAILURE = "synthetic/handoff.json: offline research handoff validation failed"


class HandoffExampleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for name in ("examples", "schemas"):
            shutil.copytree(ROOT / name, self.root / name)
        self.path = self.root / "examples/synthetic/handoff.json"
        self.original = self.path.read_bytes()
        self.fixture = json.loads(self.original)

    def write(self, value):
        self.path.write_text(json.dumps(value), encoding="utf-8")

    def test_complete_fixture_registered_and_consistent(self):
        self.assertEqual(validate(self.root), [])

    def test_missing_fixture_or_schema_cannot_be_skipped(self):
        self.path.unlink()
        self.assertEqual(validate(self.root), [FAILURE])
        self.path.write_bytes(self.original)
        (self.root / "schemas/research-handoff.schema.json").unlink()
        self.assertEqual(validate(self.root), [FAILURE])

    def test_inner_bytes_and_separate_decisions_reach_runtime(self):
        for kind in ("artifact", "producer", "rights", "receiver"):
            with self.subTest(kind=kind):
                value = deepcopy(self.fixture)
                if kind == "artifact":
                    key = next(iter(value["artifact_json"]))
                    value["artifact_json"][key] += " "
                elif kind == "producer":
                    proposal = json.loads(value["proposal_json"])
                    proposal["producer"]["commit"] = "b" * 40
                    value["proposal_json"] = json.dumps(proposal)
                else:
                    decisions = json.loads(value["fixture_decisions_json"])
                    for decision in decisions["decisions"]:
                        if decision["role"] == kind:
                            decision["state"] = "unknown"
                    value["fixture_decisions_json"] = json.dumps(decisions)
                self.write(value)
                self.assertEqual(validate(self.root), [FAILURE])

    def test_non_synthetic_and_unregistered_wrapper_fields_refused(self):
        for change in ({"synthetic": False}, {"untrusted-sentinel": "payload"}):
            value = deepcopy(self.fixture)
            value.update(change)
            self.write(value)
            self.assertEqual(validate(self.root), [FAILURE])

    def test_malformed_or_oversized_wrapper_has_fixed_diagnostic(self):
        malformed = [
            b'{"untrusted-sentinel": 1, "untrusted-sentinel": 2}',
            b'{"synthetic": NaN}', b'\xff',
            b'[' * 1200 + b'0' + b']' * 1200,
            b' ' * 1_048_577,
        ]
        for raw in malformed:
            with self.subTest(size=len(raw)):
                self.path.write_bytes(raw)
                self.assertEqual(validate(self.root), [FAILURE])


if __name__ == "__main__":
    unittest.main()
