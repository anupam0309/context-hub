---
name: privacy-scan
description: Prove that nothing identifying a client, organization, person or tenant (names, org and environment IDs, app names, hosts, emails, home paths) or a secret leaves the machine before a commit, push, PR, tag, release, package publish or docs deploy, across one or several repos. Use whenever the user says "make sure no client names", "no names pushed", "scan before publish", "privacy check", "is this safe to push", when a push stops with privacy findings or review candidates, before any release or publish step, and after work that touched a real customer org, sandbox or log. A fixed scan checks known terms, patterns and secrets; a small model then finds names nobody listed, and the user decides each one. Never prints a known term, and stops before anything already pushed is rewritten.
---

# privacy-scan: nothing identifying leaves the machine

The leak is rarely a secret. It is a client name in a doc example, an org ID in a fixture, a tenant
host in a test, a person's name in a commit message. Two checks run on every push, in this order:

1. **Fixed scan** (`scan.py`): known terms, identifying patterns and gitleaks. A hit is a stop.
2. **Model review** (`privacy.py review`): a small model reads the same outgoing text and names
   anything else that could identify someone. Each new name is a candidate the user decides.

The shared push hook in the agent kit (`agent-kit/githooks`) runs both. Run them by hand for anything not pushed
through git (PR bodies, release notes, packages).

## Rules

- **Never print, paste or commit a known term.** Not in chat, commits, PR bodies, issues, hub pages
  or published pages. Refer to it by index (`term #3`) or code name, which is what the scan prints.
  Tests that need a term build it at runtime (`"zz" + "client" + "zz"`).
- **Candidates stay in the local session.** `privacy.py pending` shows candidate terms so the user
  can decide. They may appear in this chat, never in a commit, issue, hub page or published page.
- **Ask the user about every candidate.** Never decide one yourself, and never answer for several at
  once unless the user did. One standing exception: a name this system itself created (one of its
  repo, skill, script or page names) you may record as `allow`. List each one in your reply. People,
  companies, IDs, hosts and places always go to the user.
- **A stop is a stop.** Fix, then re-run until clean, before the push or publish.
- **Waivers are the user's call, one push at a time.** Say which one you used, in one line:
  - `PRIVACY_REVIEW_WAIVE=1 git push` skips only the model review (for example when it cannot run).
  - `PRIVACY_SCAN_WAIVE=1 git push` skips the fixed scan and the review. Secrets are still scanned.
  - Do not re-ask for the same hit in the same session. Never use `--no-verify`.
- **Already pushed is the user's call.** If a term is in pushed history or a published version, say
  where (by index). A secret gets rotated first. Never rewrite history or force-push on your own.

## The terms file

One private file, `~/.config/privacy-scan/terms.txt` (mode 600, outside every repo), holds every
decision. `install.sh` creates it and merges the old `aliases.txt` and `allow.txt` into it.

| Line | Meaning | Fix in the text |
| --- | --- | --- |
| `<term>` | flagged | replace with a neutral form ([neutral forms](references/neutral-forms.md)) |
| `<term> = <CodeName>` | flagged | replace with that code name, every time |
| `<term> = allow` | never flagged | none |
| `<term> = allow:<owner/repo>` | flagged, except on that repo's confirmed private remote | none there |

Write it only through `privacy.py decide` (review answers) or `privacy.py add --from <scratch-file>`
(known terms you wrote to a scratch file with a file tool), so a term never goes through a shell
command. Copy it to a new device by a private channel, so code names stay the same everywhere.

## Workflow

### 1. Fixed scan

```bash
python3 -I ~/.agents/skills/privacy-scan/scripts/scan.py --repo <repo> [--repo <repo2>] \
  [--path <file-or-folder>] [--remote-path <pr-body>] [--terms <task-terms.txt>] [--strict] [--range <A..B>]
```

- Exit 0 clean, 1 findings, 2 error. Write the output to a file and read all of it.
- It scans the diff against what the remote has (upstream, then `origin/HEAD`, then `origin/main` or
  `origin/master`; `--base <ref>` overrides), untracked files, file names, commit messages and emails.
- `--path` scans files outside git and reports every hit. `--remote-path` is for a file going to the
  repo's own remote, such as a PR body. `--range` scans exactly those commits (the hook uses it).
- `--owned-only` skips only terms the repo owns (`allow:<repo>`), never a value merely already on the
  remote. The hub's own hook uses it for its whole-tree scan.
- Patterns it checks without any term: personal emails, Salesforce My Domain, CloudHub and Workday
  hosts, Salesforce org IDs, `/Users/<name>/` paths, private IPs. gitleaks checks secrets.
- Fix each finding as its line says: a code name replaces its term; anything else gets a neutral form.
  Reword unpushed commit messages. Re-run until 0 findings.

### 2. Model review

```bash
python3 -I ~/.agents/skills/privacy-scan/scripts/privacy.py review --repo <repo> [--range <A..B>] [--remote-path <file>]
```

- Run it after the fixed scan is clean. Exit 0 clean, 1 candidates, 2 it could not run.
- Output lists `candidate p<N>  <location>  <category>`, never the term.
- `--all` reviews every tracked file: use it before a repo goes public.
- Exit 2 means the push must stop. Tell the user why (the message says) and offer the review waiver.

### 3. Decide

1. Show the candidates: `python3 -I ~/.agents/skills/privacy-scan/scripts/privacy.py pending --repo <repo>`
2. Ask the user, for each candidate, one of these (use the question tool, one option each):
   - **code**: identifying; a new random code name replaces it.
   - **remove**: identifying; a neutral form replaces it.
   - **allow**: not identifying (a public vendor, an invented name); never ask again.
   - **repo**: fine in this repo only, while its remote is private.
   - `code:<Name>` reuses a code name the user already has for the same thing.
3. Record the answers: `python3 -I .../privacy.py decide --repo <repo> p1=code p2=allow`
4. Fix the text as `decide` says, then run steps 1 and 2 again until both are clean.

### 4. Report

Say what was scanned (repos, bases, files, commits), the results, and what you changed. Name hits by
file:line and index or candidate id only. Pass on any "private remote already holds" note: a term you
did not expect there may be an earlier mistake, so tell the user and let them decide.

## Gotchas

- Confirmed private means every push URL of every remote gets a 404 to an anonymous request (github.com
  only) and `git ls-remote` shows a branch or tag holding the base. No network, a redirect, a rate
  limit or a credential in the URL all mean nothing is skipped. `--strict` turns skipping off.
- "Already there" is narrow on purpose: same case, whole word, longer than five characters, unless an
  `allow:<repo>` line names the repo. A library name common in the repo also reads as held: check it.
- `--strict` still checks only what is new since the base. It does not clear a repo for going public;
  use `privacy.py review --all` plus a whole-history check for that.
- Very short terms match as whole words only. Add a longer form when the short one is a common word.
- An empty terms file is fine on a new device (the review still runs), but copy the file over before
  deciding anything, or the same client gets a second code name.
- The model review can miss a name. It lowers the risk; it does not prove absence. The fixed scan is
  the guarantee for terms you know.
- The review sends the outgoing text to the model provider. Text already headed to a remote is the
  same text, so this adds the provider, not a new audience.
- Pipes such as `| head` hide the exit code and can cut output. Write to a file or use `--json`.
- A file excluded by `.gitignore` is not scanned. A generated artifact you publish goes through `--path`.
- Evidence from a real tenant goes in docs only in neutral form: platform, region type and versions.

See [building the term list](references/terms.md) for what to add by hand after work on a real org.
