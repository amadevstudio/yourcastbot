# -*- coding: utf-8 -*-
"""Every test file in the repository is run by CI: a lock nobody runs locks nothing (16 were left out
of the workflow's list, audit 2026-12-18).

Run from the repo root: python deploy/test_ci_coverage.py
"""
import os
import re
import subprocess

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    tracked = subprocess.run(["git", "ls-files", "*test_*.py"], cwd=_ROOT, capture_output=True, text=True,
                             check=True).stdout.split()
    tests = {path for path in tracked if os.path.basename(path).startswith("test_")}
    workflow = open(os.path.join(_ROOT, ".github", "workflows", "main.yml"), encoding="utf-8").read()
    run = set(re.findall(r"python3? (\S*test_\w+\.py)", workflow))
    missing = sorted(tests - run)
    if missing:
        raise AssertionError("test files CI does not run (add them to .github/workflows/main.yml): %s" % missing)
    print("ok  CI runs all %d test files" % len(tests))


if __name__ == "__main__":
    main()
