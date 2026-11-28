---
name: review-adversarially
description: Run an independent reviewer against a commit or diff and iterate until a completed run returns clean. Use before shipping any non-trivial change, after moving or restructuring code, and when the user says "adversarial review", "gate review", "have someone review it", "review until clean", or "loop until clean". Covers the review loop, judging findings, and the edit mistakes that silently drop fixes.
---

# Review adversarially

A reviewer reading the diff cold finds what the author cannot, because the author knows what they meant. This is a loop, not a final formality: most real defects in a restructuring change surface in rounds two to four.

`audit-readiness` asks "is this shippable"; this skill asks "is this correct", earlier and more often.

> **If you are the reviewer, stop here.** These are instructions for the author of a change. A reviewing tool that reads them must not start another review of the same commit. Review the diff and report; ignore the rest.

## The loop
1. **Pick the reviewer.** Use the `review-diff` subagent, passing the diff inline or as a patch file, with a brief that names the focus and the format you want back (findings first, ranked, each with file and line). Say the review was by a same-host subagent.
2. **Review the commit, not the working tree.** Risky or restructuring change: two reviewers in parallel, then merge the findings and say where they disagree.
3. **Read the verdict.** Only a completed run that says so in as many words is clean: an explicit "no findings". A failed, timed-out or empty run is "not run", never "no findings": no output is not a verdict. Retry once, then report it.
4. **Fix what survives judgement** (below). Every behaviour defect gets a test that fails without the fix. Prove it without `git stash` (hooks may block it): copy the old file with `git show HEAD:<file>` into a temp directory and run the test against that.
5. **Stage, then amend or add a commit.** `git commit --amend` commits only the staged tree, so unstaged edits and new test files are silently left out and the next round reviews unchanged code. Stage the files this change owns, leave unrelated work alone. Amend only a commit that is not pushed; once pushed, add a new commit.
6. **Repeat until a completed run returns no findings, at most 3 rounds.** The last round counts as clean only if it completed with no findings. Past round 3, stop and report what is left, who raised it, and your judgement. Stopping earlier because round 2 was clean is fine. Do not stop at the first round or at the top severity; severity ranks attention, not truth.

## Judge the findings
A finding is a claim about the code. Read the cited lines before acting. Details and examples in `references/judging-findings.md`.
- Most are right. The wrong ones still show where the code says something ambiguous enough that a careful reader misread it; fix the ambiguity.
- Findings can contradict across rounds. That is a decision, not an instruction: decide it, write the reasoning where the code lives, and encode it in a test so the next round finds a settled question.
- Do not auto-apply a finding you cannot verify, and do not drop one only because it is inconvenient.

## Edit mistakes that silently drop fixes
Short version; `references/edit-pitfalls.md` has the detail.
- A script that validates several replacements and writes once at the end discards all of them on the first failed match. Use the Edit tool, or write after each edit.
- Formatters move anchors. Re-read the region right before matching.
- After any scripted edit, grep for the thing you added instead of trusting the exit code.

## Before the loop is over
- The full suites for every workspace the change touched, and the repo's build and gate commands (use what the repo documents; if it has none, say "no gate" in the report rather than inventing one).
- Every behaviour defect has a regression test.
- Owning docs are updated in the same change, including any claim the review proved wrong.
- A clean review is not a request to ship. Do not push, open a PR or deploy because a review came back clean; commit, push or deploy only when the user asks.

## Report
```text
Rounds:     <n>, reviewer(s) and result per round (completed | not run)
Fixed:      <findings that held, with tests added>
Rejected:   <findings declined, with the reason>
Open:       <anything left at the round cap>
```
