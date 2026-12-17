"""Keep INDEX.md (#120) pointing at definitions that exist in this checkout."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "INDEX.md"
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
LINES = re.compile(r"L(\d+)(?:-L(\d+))?")


def github_slug(heading):
    """Approximate GitHub's heading anchor for plain ASCII headings."""
    text = heading.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def heading_slugs(path):
    slugs = set()
    in_fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_fence = not in_fence
        elif not in_fence and line.startswith("#"):
            slugs.add(github_slug(line.lstrip("#")))
    return slugs


def local_link_problems(markdown, base):
    """Return one message per local link that does not resolve under base."""
    problems = []
    for target in LINK.findall(markdown):
        if re.match(r"[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
            continue
        path_part, _, anchor = target.partition("#")
        path = (base / path_part).resolve() if path_part else None
        if path is None:
            problems.append(f"{target}: in-page anchor without a file")
            continue
        if base.resolve() not in path.parents and path != base.resolve():
            problems.append(f"{target}: leaves the repository")
            continue
        if not path.exists():
            problems.append(f"{target}: missing")
            continue
        if not anchor:
            continue
        if path.is_dir():
            problems.append(f"{target}: anchor on a directory")
            continue
        lines = LINES.fullmatch(anchor)
        if lines:
            first = int(lines.group(1))
            last = int(lines.group(2) or first)
            count = len(path.read_text(encoding="utf-8").splitlines())
            if not 1 <= first <= last <= count:
                problems.append(f"{target}: lines outside 1-{count}")
        elif path.suffix == ".md":
            if anchor not in heading_slugs(path):
                problems.append(f"{target}: no such heading")
        else:
            problems.append(f"{target}: unsupported anchor")
    return problems


class VocabularyIndexLinkTests(unittest.TestCase):
    def test_every_local_link_and_citation_resolves(self):
        text = INDEX.read_text(encoding="utf-8")
        self.assertGreater(len(LINK.findall(text)), 40)
        self.assertEqual(local_link_problems(text, ROOT), [])

    def test_schemas_named_in_index_are_json_schemas(self):
        text = INDEX.read_text(encoding="utf-8")
        schemas = sorted({t for t in LINK.findall(text) if t.endswith(".schema.json")})
        self.assertGreaterEqual(len(schemas), 20)
        for target in schemas:
            body = (ROOT / target).read_text(encoding="utf-8")
            self.assertIn('"$schema"', body, target)


class LinkCheckerNegativeTests(unittest.TestCase):
    def setUp(self):
        self.base = ROOT

    def test_missing_file_is_reported(self):
        self.assertEqual(local_link_problems("[x](docs/no-such-file.md)", self.base),
                         ["docs/no-such-file.md: missing"])

    def test_line_citation_past_end_is_reported(self):
        problems = local_link_problems("[x](INDEX.md#L1-L999999)", self.base)
        self.assertEqual(len(problems), 1)
        self.assertIn("lines outside", problems[0])

    def test_reversed_line_range_is_reported(self):
        problems = local_link_problems("[x](INDEX.md#L5-L2)", self.base)
        self.assertEqual(len(problems), 1)

    def test_unknown_heading_is_reported(self):
        self.assertEqual(local_link_problems("[x](README.md#no-such-heading-here)", self.base),
                         ["README.md#no-such-heading-here: no such heading"])

    def test_path_outside_repository_is_reported(self):
        problems = local_link_problems("[x](../outside.md)", self.base)
        self.assertEqual(problems, ["../outside.md: leaves the repository"])

    def test_external_links_and_valid_targets_pass(self):
        text = ("[a](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/120) "
                "[b](docs/RESEARCH_HANDOFFS.md#offline-mapping-rehearsal-proposal-cp-0202) "
                "[c](INDEX.md#L1) [d](src/)")
        self.assertEqual(local_link_problems(text, self.base), [])

    def test_slug_drops_punctuation(self):
        self.assertEqual(github_slug(" Offline mapping rehearsal proposal (CP-02.02)"),
                         "offline-mapping-rehearsal-proposal-cp-0202")


if __name__ == "__main__":
    unittest.main()
