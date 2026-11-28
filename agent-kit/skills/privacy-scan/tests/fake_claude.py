#!/usr/bin/env python3
"""Stands in for `claude -p` in tests. Names every capitalized two-word name in the lines it is given.

FAKE_CLAUDE_MODE: ok (default), fail (exit 1), no-canary (drops the planted check name), canary-only,
extra:<term> (also names this term), no-structured:<text> (a reply without a structured answer). FAKE_CLAUDE_LOG: append each call's arguments and cwd, as JSON.
"""
import json
import os
import re
import sys

# The real CLI reads and writes UTF-8 on every system; Windows' default here is a code page.
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
text = sys.stdin.read()
mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")
if os.environ.get("FAKE_CLAUDE_LOG"):
    with open(os.environ["FAKE_CLAUDE_LOG"], "a") as log:
        log.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "files": os.listdir("."), "stdin": text}) + "\n")
if mode == "fail":
    print(json.dumps({"is_error": True, "result": "Not logged in"}))
    sys.exit(1)
if mode.startswith("no-structured:"):  # a normal reply with no structured answer; its text names someone
    print(json.dumps({"is_error": False, "result": "I found " + mode[14:]}))
    sys.exit(0)
names = []
for line in text.splitlines():
    match = re.match(r"L\d+ .*?: (.*)", line)
    if match:
        names += re.findall(r"(?=\b([A-Z][a-z]+ [A-Z][a-z]+)\b)", match.group(1))
canary = [n for n in names if any(n.endswith(" " + last) for last in os.environ.get("FAKE_CANARY_LAST", "").split())]
if mode == "no-canary":
    names = [n for n in names if n not in canary]
elif mode == "canary-only":
    names = canary
elif mode.startswith("extra:"):
    names.append(mode[6:])
found = [{"term": n, "category": "person", "reason": "a name"} for n in names]
print(json.dumps({"is_error": False, "total_cost_usd": 0.0001, "structured_output": {"candidates": found}}))
