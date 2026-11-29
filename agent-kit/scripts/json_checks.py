#!/usr/bin/env python3
"""The JSON checks install.sh needs, so the kit needs no tool beyond Python.

  python3 -I scripts/json_checks.py settings <settings.json> <bash-guard.py> apply|check
      Claude Code's settings. A missing file is created (apply only) with the command guard. An existing
      file is never edited: if it lacks the guard, the entry to add is printed. Exit 1 when the guard is
      not registered.
  python3 -I scripts/json_checks.py only-key <file.json> <key>
      Exit 0 when the file is a JSON object whose only key is <key>.

Standard library only.
"""
import json
import os
import re
import sys


def normal(path):
    """One spelling for a path: forward slashes, and Git Bash's /c/... written as c:/..."""
    path = path.replace("\\", "/")
    path = re.sub(r"(?<![\w:./-])/([A-Za-z])/", r"\1:/", path)
    path = re.sub(r"(?<![\w./-])([A-Za-z]):/", lambda drive: drive.group(1).lower() + ":/", path)
    return path.lower() if os.name == "nt" else path


def entry(guard):
    command = f'python3 -I "{guard}"'
    return {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}]}}


def load(path):
    with open(path, encoding="utf-8-sig") as handle:
        return json.load(handle)


def registers(data, guard):
    try:
        for group in data["hooks"]["PreToolUse"]:
            if "Bash" not in group.get("matcher", ""):
                continue
            if any(normal(guard) in normal(hook.get("command", "")) for hook in group.get("hooks", [])):
                return True
    except (AttributeError, KeyError, TypeError):
        return False
    return False


def settings(path, guard, mode):
    if not os.path.lexists(path):
        if mode != "apply":
            print(f"DRIFT    {path} is missing (./install.sh creates it)")
            return 1
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry(guard), indent=2) + "\n")
        print(f"wrote    {path}")
        return 0
    try:
        data = load(path)
    except (OSError, ValueError) as err:
        print(f"DRIFT    {path} cannot be read as JSON ({err})")
        return 1
    if registers(data, guard):
        print(f"ok       {path} registers bash-guard")
        return 0
    print(f"DRIFT    {path} does not register {guard}")
    print("         Add this to it (merge with any \"hooks\" already there), or ask your laptop agent to:")
    print(f"         {json.dumps(entry(guard))}")
    return 1


def only_key(path, key):
    try:
        data = load(path)
    except (OSError, ValueError):
        return 1
    return 0 if isinstance(data, dict) and list(data) == [key] else 1


def main(argv):
    if len(argv) == 4 and argv[0] == "settings" and argv[3] in ("apply", "check"):
        return settings(*argv[1:])
    if len(argv) == 3 and argv[0] == "only-key":
        return only_key(*argv[1:])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
