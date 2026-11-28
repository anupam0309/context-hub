# Edit mistakes that silently drop fixes

Both end with you believing a fix landed when it did not.

## All-or-nothing edit scripts
A script that does several `assert count == 1` replacements and calls `write()` once at the bottom rolls back every successful edit when a later anchor fails to match. It looks like a partial failure and is a total one. Prefer the Edit tool (one change, checked). If you must script it, write after each edit, or re-read the file and confirm every change is present.

## Formatters move your anchors
Running a formatter between edits reflows lines and wraps long ones, so an anchor copied from an earlier read no longer matches. Re-read the region immediately before matching, and prefer short unique anchors over long formatted blocks.

## Amend leaves things out
`git commit --amend` commits the staged tree. Unstaged edits and brand-new files are not in it, so the next review round sees unchanged code and comes back clean because nothing moved. Before the next round: `git status -sb`, stage what this change owns, and confirm the commit's file list with `git show --stat`.

## Verify, do not trust exit codes
After any scripted or batched edit:
```
rg -n "<the thing you just added>" path/to/file
git diff --stat
```
A zero exit from a typecheck alone is not proof that a build works; run the repo's build and gate.
