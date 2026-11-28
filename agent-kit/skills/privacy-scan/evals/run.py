#!/usr/bin/env python3
"""Measure the privacy reviewer on labelled cases. Calls the real model, so it needs a logged-in claude CLI.

  python3 -I evals/run.py                     every case, 3 runs each, compared with baseline.json
  python3 -I evals/run.py --case <id> --runs 1
  python3 -I evals/run.py --update-baseline   after a change that should become the new bar

Recall comes first: a missed name is a leak, a false alarm costs one question. A run fails when recall
drops more than TOLERANCE below the baseline, so a prompt or model change must not lower it. False
positives are reported, and fail only when they rise by more than half again over the baseline.
Each case's decided terms are passed in directly, so the user's own terms.txt is never read.
Costs about $0.03 for the full set.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("privacy", HERE.parent / "scripts" / "privacy.py")
assert spec is not None and spec.loader is not None
privacy = importlib.util.module_from_spec(spec)
sys.modules["privacy"] = privacy
spec.loader.exec_module(privacy)

CASES = HERE / "cases.json"
BASELINE = HERE / "baseline.json"
TOLERANCE = 0.03  # about one miss in the full set, so model variance alone does not fail a run


def matches(candidate: str, label: str) -> bool:
    a, b = candidate.lower(), label.lower()
    return a in b or b in a


def run_case(case: dict) -> list[str]:
    """The candidates one review returns for this case."""
    items = [(location, text) for location, text in case["lines"]]
    decided = case.get("allowed", []) + case.get("codes", [])
    review = privacy.review_items(items, root=None, use_cache=False,
                                  decided=privacy.Decided(passable_words=decided))
    return [c.term for c in review.candidates]


def score(case: dict, found: list[str]) -> tuple[int, int, list[str], list[str]]:
    """(expected hits, false positives, missed labels, unlabelled candidates)."""
    hits = [e for e in case["expect"] if any(matches(f, e) for f in found)]
    expected_match = [f for f in found if any(matches(f, e) for e in case["expect"])]
    false = [f for f in found if f not in expected_match and any(matches(f, n) for n in case["never"])]
    extra = [f for f in found if f not in expected_match and f not in false]
    missed = [e for e in case["expect"] if e not in hits]
    return len(hits), len(false), missed, extra


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--case", action="append", default=[], help="only this case id (repeatable)")
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args(argv)
    cases = [c for c in json.loads(CASES.read_text())["cases"] if not args.case or c["id"] in args.case]
    jobs = [(case, run) for case in cases for run in range(args.runs)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda job: (job[0], run_case(job[0])), jobs))
    total_hits = total_expected = total_false = 0
    for case in cases:
        runs = [found for c, found in results if c is case]
        line = []
        for found in runs:
            hits, false, missed, extra = score(case, found)
            total_hits += hits
            total_expected += len(case["expect"])
            total_false += false
            note = f"{hits}/{len(case['expect'])}"
            if false:
                note += f" fp={false}"
            if missed:
                note += f" missed={missed}"
            if extra:
                note += f" extra={extra}"
            line.append(note)
        print(f"{case['id']:<34} " + " | ".join(line))
    recall = total_hits / total_expected if total_expected else 1.0
    print(f"\nmodel {privacy.MODEL}, {args.runs} run(s): recall {recall:.3f} ({total_hits}/{total_expected}), "
          f"false positives {total_false}")
    if args.update_baseline:
        BASELINE.write_text(json.dumps({"model": privacy.MODEL, "runs": args.runs, "recall": round(recall, 3),
                                        "falsePositives": total_false}, indent=2) + "\n")
        print(f"wrote {BASELINE.name}")
        return 0
    if args.case or not BASELINE.is_file():
        return 0
    base = json.loads(BASELINE.read_text())
    if base["runs"] != args.runs or base["model"] != privacy.MODEL:
        print(f"baseline is for {base['model']} with {base['runs']} run(s): not compared")
        return 0
    failed = recall < base["recall"] - TOLERANCE
    failed |= total_false > max(base["falsePositives"] * 1.5, base["falsePositives"] + 2)
    print(f"baseline recall {base['recall']}, false positives {base['falsePositives']}: "
          f"{'FAIL' if failed else 'ok'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
