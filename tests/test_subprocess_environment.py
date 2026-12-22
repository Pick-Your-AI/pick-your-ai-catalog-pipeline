"""Harmless startup checks for the test-child environment."""
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from tests.subprocess_environment import child_environment


class ChildEnvironmentTests(unittest.TestCase):
    def test_windows_startup_variables_are_allowlisted(self):
        parent = {"SYSTEMROOT": r"C:\Windows", "TEMP": r"C:\Temp",
                  "PYTHONUSERBASE": r"C:\UserBase",
                  "SYNTHETIC_PRIVATE_MARKER": "fixture", "PYTHONTRACEMALLOC": "1"}
        with patch.dict(os.environ, parent, clear=True):
            env = child_environment(platform="nt", PYTHONDONTWRITEBYTECODE="1")
        self.assertEqual(env, {"SYSTEMROOT": parent["SYSTEMROOT"], "TEMP": parent["TEMP"],
                               "PYTHONUSERBASE": parent["PYTHONUSERBASE"],
                               "PYTHONDONTWRITEBYTECODE": "1"})

    def test_posix_startup_variables_include_pythonuserbase(self):
        parent = {"HOME": "/tmp/home", "PYTHONUSERBASE": "/tmp/base",
                  "SYNTHETIC_PRIVATE_MARKER": "fixture", "PYTHONTRACEMALLOC": "1"}
        with patch.dict(os.environ, parent, clear=True):
            env = child_environment(platform="posix")
        self.assertEqual(env, {"HOME": parent["HOME"], "PYTHONUSERBASE": parent["PYTHONUSERBASE"]})

    def test_unapproved_override_is_rejected(self):
        with self.assertRaises(ValueError):
            child_environment(SYNTHETIC_PRIVATE_MARKER="fixture")

    def test_child_starts_and_does_not_inherit_unrelated_values(self):
        with patch.dict(os.environ, {"SYNTHETIC_PRIVATE_MARKER": "fixture"}):
            env = child_environment(PYTHONHASHSEED="42")
        child = subprocess.run(
            [sys.executable, "-c", "import json,os,socket; print(json.dumps([os.getenv('SYNTHETIC_PRIVATE_MARKER'), os.getenv('PYTHONHASHSEED')]))"],
            env=env, capture_output=True, text=True, check=True, timeout=10,
        )
        self.assertEqual(json.loads(child.stdout), [None, "42"])
        if os.name == "nt" and "SYSTEMROOT" in os.environ:
            self.assertEqual(env["SYSTEMROOT"], os.environ["SYSTEMROOT"])


if __name__ == "__main__":
    unittest.main()
