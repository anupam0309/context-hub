#!/usr/bin/env python3
"""Stop a hub clone fetching the hub's generated search index branch. install.sh runs this.

  python3 -I scripts/hub_fetch_rule.py <hub clone> check    report only; exit 1 when the rule is missing
  python3 -I scripts/hub_fetch_rule.py <hub clone> apply    add the rule and drop the fetched branch

The branch name comes from the hub's own scripts/hub.py (the INDEX_BRANCH line), so it lives in one place.
A negative fetch rule needs Git 2.29; older Git would fail every fetch, so it is never added there.
Standard library only.
"""
import os
import re
import subprocess
import sys

BRANCH_LINE = re.compile(r'^INDEX_BRANCH = "([a-z0-9-]+)"', re.M)
GIT_VERSION = re.compile(r"git version (\d+)\.(\d+)")


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def index_branch(clone):
    try:
        with open(os.path.join(clone, "scripts", "hub.py"), encoding="utf-8") as handle:
            found = BRANCH_LINE.search(handle.read())
    except OSError:
        return None
    return found.group(1) if found else None


def git_is_new_enough():
    found = GIT_VERSION.search(git("version").stdout)
    return bool(found) and (int(found.group(1)), int(found.group(2))) >= (2, 29)


def main(argv):
    if len(argv) != 2 or argv[1] not in ("check", "apply"):
        print(__doc__)
        return 2
    clone, mode = argv
    branch = index_branch(clone)
    if not branch:
        print(f"skip     {clone} has no search index branch yet")
        return 0
    if not git_is_new_enough():
        print(f"DRIFT    {git('version').stdout.strip()} is older than 2.29, so {clone} cannot skip {branch}. Update Git.")
        return 1
    rule = f"^refs/heads/{branch}"
    rules = git("config", "--local", "--get-all", "remote.origin.fetch", cwd=clone).stdout.splitlines()
    if rule in rules:
        print(f"ok       {clone} never fetches {branch}")
        return 0
    if mode == "check":
        print(f"DRIFT    {clone} fetches {branch}; run ./install.sh")
        return 1
    added = git("config", "--local", "--add", "remote.origin.fetch", rule, cwd=clone)
    if added.returncode:
        print(f"DRIFT    {clone}: could not add the fetch rule: {added.stderr.strip()}")
        return 1
    git("update-ref", "-d", f"refs/remotes/origin/{branch}", cwd=clone)
    print(f"fetch    {clone} never fetches {branch}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
