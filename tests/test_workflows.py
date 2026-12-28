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


def _strip_yaml_scalar(value):
    text = re.sub(r"\s+#.*$", "", value).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        text = text[1:-1].strip()
    return text


def _is_disabled_if(expr):
    cleaned = _strip_yaml_scalar(expr)
    if cleaned.startswith("${{") and cleaned.endswith("}}"):
        cleaned = cleaned[3:-2].strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()
    for part in cleaned.split("&&"):
        token = part.strip().lower()
        if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
            token = token[1:-1].strip()
        if token in ("false", "0", "failure()", "cancelled()", "!success()"):
            return True
    return False


def _job_run_commands(text, job_name="ci-required"):
    """Return active single-line or block ``run:`` commands inside ``job_name``."""
    lines = text.splitlines()
    in_jobs = False
    job_indent = None
    in_job = False
    in_steps = False
    steps_indent = None
    item_indent = None
    step_key_indent = None
    step_cmds = []
    step_disabled = False
    has_step = False
    commands = []

    def flush_step():
        nonlocal has_step, step_cmds, step_disabled, step_key_indent
        if has_step and not step_disabled:
            commands.extend(step_cmds)
        has_step = False
        step_cmds = []
        step_disabled = False
        step_key_indent = None

    def parse_step_key(key_line, key_indent, idx):
        nonlocal step_disabled
        if_match = re.match(r"^if:[ \t]*(.*)$", key_line)
        if if_match:
            if _is_disabled_if(if_match.group(1)):
                step_disabled = True
            return idx + 1
        coe_match = re.match(r"^continue-on-error:[ \t]*(.*)$", key_line)
        if coe_match:
            if _strip_yaml_scalar(coe_match.group(1)).lower() == "true":
                step_disabled = True
            return idx + 1
        run_match = re.match(r"^run:[ \t]*(.*)$", key_line)
        if run_match:
            rhs = run_match.group(1).strip()
            if rhs in ("|", ">", "|-", ">-"):
                block_lines = []
                j = idx + 1
                block_indent = None
                while j < len(lines):
                    nxt = lines[j]
                    if not nxt.strip():
                        j += 1
                        continue
                    nxt_indent = len(nxt) - len(nxt.lstrip(" "))
                    if nxt_indent <= key_indent:
                        break
                    if block_indent is None:
                        block_indent = nxt_indent
                    block_lines.append(nxt[block_indent:].rstrip())
                    j += 1
                step_cmds.extend(cmd.strip() for cmd in block_lines
                                 if cmd.strip() and not cmd.strip().startswith("#"))
                return j
            step_cmds.append(rhs)
        return idx + 1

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
        if not in_steps:
            job_if = re.match(r"^if:[ \t]*(.*)$", stripped)
            if job_if and _is_disabled_if(job_if.group(1)):
                return []
            if re.match(r"^steps:\s*(?:#.*)?$", stripped):
                in_steps = True
                steps_indent = indent
            i += 1
            continue
        if indent < steps_indent or (indent == steps_indent and not re.match(r"^-(?:\s|$)", stripped)):
            flush_step()
            in_steps = False
            continue
        if re.match(r"^-(?:\s|$)", stripped) and (item_indent is None or indent == item_indent):
            flush_step()
            item_indent = indent
            has_step = True
            after_dash = stripped[1:].lstrip(" ")
            if after_dash:
                step_key_indent = line.index(after_dash)
                i = parse_step_key(after_dash, step_key_indent, i)
                continue
            i += 1
            continue
        if has_step:
            if step_key_indent is None:
                step_key_indent = indent
            if indent == step_key_indent:
                i = parse_step_key(stripped, step_key_indent, i)
                continue
        i += 1
    flush_step()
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

    def test_disabled_required_steps_are_rejected(self):
        disabled_steps = (
            "jobs:\n"
            "  ci-required:\n"
            "    steps:\n"
            "      - name: Disabled before run\n"
            "        if: false\n"
            "        run: python scripts/validate_plan.py\n"
            "      - name: Disabled after run\n"
            "        run: python scripts/validate_examples.py\n"
            "        if: ${{ false }}\n"
            "      - run: python scripts/render_docs.py --check\n"
            "        if: 'false'\n"
            "      - name: Non-blocking check\n"
            "        continue-on-error: true\n"
            "        run: python -m unittest discover -s tests -v\n"
            "      - name: Active conditional check\n"
            "        if: github.event.pull_request.draft == false\n"
            "        run: echo active\n"
        )
        cmds = _job_run_commands(disabled_steps, "ci-required")
        self.assertEqual(cmds, ["echo active"])
        for command in EXPECTED_COMMANDS:
            self.assertNotIn(command, cmds)

        disabled_job = (
            "jobs:\n"
            "  ci-required:\n"
            "    if: ${{ false }}\n"
            "    steps:\n"
            "      - run: python scripts/validate_plan.py\n"
        )
        self.assertEqual(_job_run_commands(disabled_job, "ci-required"), [])

    def test_disabled_block_run_steps_are_rejected(self):
        for guard in ("if: false", "continue-on-error: true"):
            with self.subTest(guard=guard):
                workflow = (
                    "jobs:\n"
                    "  ci-required:\n"
                    "    steps:\n"
                    "      - run: |\n"
                    "          python scripts/validate_plan.py\n"
                    "          python scripts/validate_examples.py\n"
                    f"        {guard}\n"
                )
                cmds = _job_run_commands(workflow, "ci-required")
                self.assertEqual(cmds, [])
                for command in EXPECTED_COMMANDS:
                    self.assertNotIn(command, cmds)

    def test_block_run_step_followed_by_sibling_key_yields_only_commands(self):
        workflow = (
            "jobs:\n"
            "  ci-required:\n"
            "    steps:\n"
            "      - run: |\n"
            "          python scripts/validate_plan.py\n"
            "        name: Validate plan\n"
        )
        self.assertEqual(_job_run_commands(workflow, "ci-required"),
                         ["python scripts/validate_plan.py"])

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
