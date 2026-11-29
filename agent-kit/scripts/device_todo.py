#!/usr/bin/env python3
"""Steps that Git cannot carry to another machine, kept in device-todo.md until every device has done them.

  python3 -I scripts/device_todo.py            list this device's pending steps, and rows to clean out
  python3 -I scripts/device_todo.py --check    same, exit 1 when this device has a pending step
  python3 -I scripts/device_todo.py done <id>  mark a step done here; the row is deleted once every device is done

This device's name is the one line in ~/.config/context-hub/device-name. Standard library only.
"""
import datetime
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TODO = os.environ.get("CONTEXT_HUB_DEVICE_TODO", os.path.join(ROOT, "device-todo.md"))
NAME_FILE = os.environ.get("CONTEXT_HUB_DEVICE_NAME", os.path.expanduser("~/.config/context-hub/device-name"))
MAX_AGE_DAYS = 30
ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*(\d{4}-\d{2}-\d{2})\s*\|(.*)\|([^|]*)\|\s*$")


def read():
    with open(TODO, encoding="utf-8") as handle:
        lines = handle.read().split("\n")
    devices = []
    for line in lines:
        if line.startswith("Devices:"):
            devices = [d.strip() for d in line.split(":", 1)[1].split(",") if d.strip()]
    return lines, devices


def parse(line):
    match = ROW.match(line)
    if not match:
        return None
    done = [d.strip() for d in match.group(4).split(",") if d.strip()]
    return {"id": match.group(1), "added": match.group(2), "step": match.group(3).strip(), "done": done}


def device_name():
    try:
        with open(NAME_FILE, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def report(check, today):
    lines, devices = read()
    if not any(map(parse, lines)):
        print("ok       no device steps")
        return 0
    me = device_name()
    pending = 0
    if me not in devices:
        print(f"DEVICE   name this device: write one of {', '.join(devices)} (or a new name, added to Devices:) to {NAME_FILE}")
        return 1 if check else 0
    for row in filter(None, map(parse, lines)):
        age = (today - datetime.date.fromisoformat(row["added"])).days
        if all(d in row["done"] for d in devices):
            print(f"CLEAN    #{row['id']} is done on every device: run done {row['id']} or delete the row")
        elif age > MAX_AGE_DAYS:
            print(f"STALE    #{row['id']} is {age} days old: delete the row and tell the user which devices skipped it")
        if me not in row["done"]:
            pending += 1
            print(f"TODO     #{row['id']} {row['step']}")
    if not pending:
        print(f"ok       no device steps pending on {me}")
    return 1 if check and pending else 0


def mark_done(step_id):
    lines, devices = read()
    me = device_name()
    if me not in devices:
        print(f"device_todo: this device has no name in {NAME_FILE}", file=sys.stderr)
        return 2
    for index, line in enumerate(lines):
        row = parse(line)
        if not row or row["id"] != step_id:
            continue
        if me not in row["done"]:
            row["done"].append(me)
        if all(d in row["done"] for d in devices):
            del lines[index]
            print(f"removed  #{step_id}: done on every device")
        else:
            lines[index] = f"| {row['id']} | {row['added']} | {row['step']} | {', '.join(row['done'])} |"
            print(f"done     #{step_id} on {me}")
        with open(TODO, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines))
        return 0
    print(f"device_todo: no step #{step_id}", file=sys.stderr)
    return 2


def main(argv):
    if argv[:1] == ["done"] and len(argv) == 2:
        return mark_done(argv[1])
    if argv in ([], ["--check"]):
        return report(argv == ["--check"], datetime.date.today())
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
