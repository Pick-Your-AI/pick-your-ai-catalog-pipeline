#!/usr/bin/env python3
"""Run the directory link adapter over real records at the crosswalk's pinned commits.

Usage:
    python scripts/check_directory_links.py --checkout datasets=../pick-your-ai-datasets \
        --checkout applications=../pick-your-ai-applications --checkout papers=../pick-your-ai-papers

Each checkout must already contain the pinned commit; this script reads git objects with
``git show`` and never fetches, writes or contacts a network service. ``--commit name=sha``
reads a different revision (for example an open pull request) to show schema drift is
quarantined. Output is a JSON summary; it is evidence for review, not a publication receipt.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from directory import _shape, link_record, load_crosswalk  # noqa: E402


def _git(checkout, *args):
    return subprocess.run(["git", "-C", str(checkout), *args], check=True,
                          capture_output=True).stdout


def records_at(checkout, commit, globs):
    names = _git(checkout, "ls-tree", "-r", "--name-only", commit).decode().splitlines()
    for name in sorted(names):
        if name.endswith(".json") and any(fnmatch.fnmatch(name, g) for g in globs):
            yield name, json.loads(_git(checkout, "show", f"{commit}:{name}"))


def check(checkouts, commits=None, crosswalk=None, allow_provisional=False):
    crosswalk = crosswalk or load_crosswalk()
    commits = commits or {}
    reports = []
    for source, checkout in sorted(checkouts.items()):
        spec = crosswalk["sources"][source]
        commit = commits.get(source, spec["commit"])
        for path, record in records_at(checkout, commit, spec["record_globs"]):
            shape = _shape(source, record)
            pinned = next((s for s in spec["schemas"] if s["record_shape"] == shape), None)
            schema_bytes = _git(checkout, "show", f"{commit}:{pinned['path']}") if pinned else None
            reports.append(link_record(record, source, schema_bytes, crosswalk=crosswalk,
                                       locator=f"{spec['repository']}@{commit}:{path}",
                                       allow_provisional=allow_provisional))
    return reports


def _pairs(values):
    result = {}
    for value in values or []:
        name, _, rest = value.partition("=")
        if not name or not rest:
            raise SystemExit(f"expected name=value, got {value!r}")
        result[name] = rest
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--checkout", action="append", required=True, help="source=path")
    parser.add_argument("--commit", action="append", help="source=sha override")
    parser.add_argument("--full", action="store_true", help="print full reports")
    parser.add_argument("--allow-provisional", action="store_true",
                        help="preview records from provisional, unaccepted producer schemas")
    args = parser.parse_args(argv)
    reports = check({k: Path(v) for k, v in _pairs(args.checkout).items()}, _pairs(args.commit),
                    allow_provisional=args.allow_provisional)
    if args.full:
        print(json.dumps(reports, indent=2, ensure_ascii=False))
    else:
        print(json.dumps([{key: r.get(key) for key in (
            "locator", "synthetic", "provisional", "status", "builder_kind_candidates", "issues")} for r in reports],
            indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
