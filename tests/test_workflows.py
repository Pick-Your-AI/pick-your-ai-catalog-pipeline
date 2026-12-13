"""Offline checks of the bootstrap CI workflow text (CP-15.01, partial).

These tests read workflow files only. They do not call GitHub and do not run
any workflow. They avoid a YAML dependency, so they inspect plain lines.
"""
from pathlib import Path
import re
import tempfile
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
    """Return top-level permissions as a dict or scalar string, or None if absent."""
    match = re.search(r"(?m)^permissions:[ \t]*([^\n#]*)(?:#.*)?$", text)
    if match is None:
        return None
    inline = match.group(1).strip()
    if inline:
        if inline.startswith("{") and inline.endswith("}"):
            inner = inline[1:-1].strip()
            if not inner:
                return {}
            pairs = {}
            for part in inner.split(","):
                if ":" not in part:
                    return None
                k, v = part.split(":", 1)
                pairs[k.strip()] = v.strip()
            return pairs
        return inline
    rest = text[match.end():]
    block_match = re.match(r"\n((?:[ \t]+\S.*\n?)+)", rest)
    if block_match is None:
        return None
    return dict(re.findall(r"(?m)^[ \t]+([a-z-]+):[ \t]*(\S+)", block_match.group(1)))


def _job_run_commands(text, job_name="ci-required"):
    """Return active single-line or block ``run:`` commands inside ``job_name``."""
    lines = text.splitlines()
    in_jobs = False
    job_indent = None
    in_job = False
    commands = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        if not in_jobs:
            if indent == 0 and re.match(r"^jobs:\s*(?:#.*)?$", stripped):
                in_jobs = True
            i += 1
            continue
        if indent == 0:
            break
        if not in_job:
            if re.match(rf"^{re.escape(job_name)}:\s*(?:#.*)?$", stripped):
                in_job = True
                job_indent = indent
            i += 1
            continue
        if indent <= job_indent:
            break
        run_match = re.match(r"^(?:-\s*)?run:[ \t]*(.*)$", stripped)
        if run_match:
            rhs = run_match.group(1).strip()
            if rhs in ("|", ">", "|-", ">-"):
                block_lines = []
                j = i + 1
                block_indent = None
                while j < len(lines):
                    nxt = lines[j]
                    if not nxt.strip():
                        j += 1
                        continue
                    nxt_indent = len(nxt) - len(nxt.lstrip(" "))
                    if nxt_indent <= indent:
                        break
                    if block_indent is None:
                        block_indent = nxt_indent
                    block_lines.append(nxt[block_indent:].rstrip())
                    j += 1
                commands.extend(cmd.strip() for cmd in block_lines if cmd.strip() and not cmd.strip().startswith("#"))
                i = j
                continue
            commands.append(rhs)
        i += 1
    return commands


def _workflow_files(workflows_dir=WORKFLOWS):
    return sorted([*workflows_dir.glob("*.yml"), *workflows_dir.glob("*.yaml")])


class ValidationWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.text = VALIDATE.read_text()

    def test_permissions_are_declared_and_read_only(self):
        permissions = _permissions_block(self.text)
        self.assertIsNotNone(permissions, "validate.yml must declare top-level permissions")
        self.assertEqual(permissions, {"contents": "read"})

    def test_runs_every_deterministic_check(self):
        commands = _job_run_commands(self.text, "ci-required")
        for command in EXPECTED_COMMANDS:
            self.assertIn(command, commands, f"missing CI step in ci-required: {command}")

    def test_job_run_command_helper_ignores_comments_and_other_jobs(self):
        sample = (
            "jobs:\n"
            "  other-job:\n"
            "    steps:\n"
            "      - run: python scripts/validate_plan.py\n"
            "  ci-required:\n"
            "    steps:\n"
            "      # - run: python scripts/validate_examples.py\n"
            "      - run: python scripts/render_docs.py --check\n"
            "      - run: python -m unittest discover -s tests -v --extra\n"
        )
        cmds = _job_run_commands(sample, "ci-required")
        self.assertEqual(cmds, [
            "python scripts/render_docs.py --check",
            "python -m unittest discover -s tests -v --extra",
        ])
        self.assertNotIn("python scripts/validate_plan.py", cmds)
        self.assertNotIn("python scripts/validate_examples.py", cmds)
        self.assertNotIn("python -m unittest discover -s tests -v", cmds)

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
        files = _workflow_files()
        self.assertTrue(files)
        for path in files:
            with self.subTest(workflow=path.name):
                self.assertIsNotNone(_permissions_block(path.read_text()),
                                     f"{path.name} lacks top-level permissions")

    def test_permissions_helper_supports_inline_and_block_forms(self):
        self.assertEqual(_permissions_block("permissions: {}\n"), {})
        self.assertEqual(_permissions_block("permissions: read-all\n"), "read-all")
        self.assertEqual(_permissions_block("permissions: {contents: read}\n"), {"contents": "read"})
        self.assertEqual(_permissions_block("permissions:\n  contents: read\n"), {"contents": "read"})
        self.assertIsNone(_permissions_block("name: no-perms\njobs:\n  a:\n    permissions: {}\n"))

    def test_workflow_files_includes_both_yml_and_yaml(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "a.yml").write_text("permissions: {}\n")
            (tmp_path / "b.yaml").write_text("permissions: read-all\n")
            (tmp_path / "c.txt").write_text("ignored\n")
            names = [p.name for p in _workflow_files(tmp_path)]
            self.assertEqual(names, ["a.yml", "b.yaml"])


if __name__ == "__main__":
    unittest.main()
