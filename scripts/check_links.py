"""Fail on a relative link in a markdown file that points at a missing file.

  python3 -I scripts/check_links.py
Skips web links, mail links and in-page anchors. Standard library only.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LINK = re.compile(r"\]\(([^)\s]+)\)|(?:src|href)=\"([^\"]+)\"")
SKIP = ("http://", "https://", "mailto:", "#")


def main():
    bad = []
    for md in sorted(ROOT.rglob("*.md")):
        if any(part in {"node_modules", ".git"} for part in md.parts):
            continue
        text = md.read_text(encoding="utf-8")
        for match in LINK.finditer(text):
            target = (match.group(1) or match.group(2)).split("#", 1)[0]
            if not target or target.startswith(SKIP) or "<" in target or "{" in target:
                continue
            if not (md.parent / target).exists():
                bad.append(f"{md.relative_to(ROOT)}: {target}")
    for line in bad:
        print(f"BROKEN {line}")
    print(f"{len(bad)} broken link(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
