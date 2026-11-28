# Hub: rules for every agent

This repo is the shared memory for one person's ideas, projects, decisions, tool choices and learning. It works across devices and AI platforms. It holds plain markdown, with no dependence on any one AI tool.

**The one rule: every fact has exactly one home. Everywhere else links to it.**

## Before you read or write

1. Run `git pull --rebase --autostash`.
2. On a laptop, run `git for-each-ref --no-merged=origin/main --exclude=refs/remotes/origin/search-index --exclude=refs/remotes/origin/HEAD --format='%(refname:short)' refs/remotes/origin`. Any branch it lists holds saves from a phone or cloud session. Merge each into `main` before writing (see "Git" below).
3. Read [INDEX.md](INDEX.md), the table of contents.
4. Open only the pages you need.

To look something up, stop here. To write, follow the steps below.

On a laptop with the context-hub agent kit, its `install.sh` turns on the push hook and stops the clone fetching the generated `search-index` branch. Without it, run `git config core.hooksPath .githooks` and `git config --add remote.origin.fetch '^refs/heads/search-index'` once on a new clone. If `git status` shows edits you did not make, another session may be working here. Stop and tell the user.

## Where does it go?

Route each fact on its own, using the first row that fits. A single message can hold several facts with different homes.

| You have | It goes in | How |
|---|---|---|
| Secret, password, token or key | Nowhere. Never write it. | If the user pasted it, tell them to change it. |
| Employer or client detail: name, code, ticket, URL, person, data | Nowhere here. If a general lesson exists, write only that lesson. | Tell the user it belongs in the work store on the work account. |
| Rule for how agents should behave, or a user preference | The agent kit's `AGENTS.md` (in your context-hub clone) | Not this repo |
| Reusable agent workflow | The agent kit's `skills/` | Not this repo |
| Code | That project's repo | Not this repo. Link to it from the project page. |
| Raw chat export or transcript | `raw/` | Gitignored. Never pushed. |
| Quick thought, with no time to file it | `inbox/YYYY-MM-DD-slug.md` | One new file each. Plain text in a `.md` file is fine. |
| A choice with reasons that should outlast this session, including a hosting or tool choice | `decisions/YYYY-MM-DD-slug.md` | New page, linked from its project |
| Goal, plan, progress, next steps or open questions of an effort | `projects/<slug>.md` | Update the existing page |
| The current pick for a kind of task | `tools/<category>.md` | Update the category page. Keep the why to one line, and link to a decision for more. |
| A concept the developer needs to learn or just learned | `learned/<concept>.md` | Update the existing page |

Choosing a host is a decision. If the user also asked a question, answer it in chat as well as filing the fact.

If nothing fits, put it in `inbox/` and say so. Never invent a new folder or page type.

**If the right home is another repo you cannot reach, or one that does not exist yet:** put the fact in an `inbox/` file, starting with the line `Belongs in: <repo>`, and tell the user. Secrets and employer or client details still go nowhere.

**If you have no shell, Python or Git,** such as in a chat app: if the hub connector is attached, look things up with `hub_search` first, use `hub_index` only to list pages or check status, open a page with `hub_read`, and save with `hub_save`, which adds a note to the separate `hub-inbox` repo. Then tell the user the note's name and the folder it will likely be filed in. Otherwise add one `inbox/` file if you can edit the repo. If you cannot, give the user the text to add. Do not edit other files.

## How to write

1. **Search first.** Run `python3 -I scripts/hub.py find <words>`. Try the words a different person would use.
2. **Update if a page exists.** Change that page. Do not start another page on the same subject.
3. **Create only if none exists.** Run `python3 -I scripts/hub.py new <type> "<title>"`. The types are `project`, `decision`, `tool` and `learned`. It refuses a title close to an existing one. Never create page files by hand.
4. **Write the content** using the rules below. Replace all placeholder text, and set `updated:` to today's date.
5. **Finish.** Run these in order:

```bash
python3 -I scripts/hub.py index
python3 -I scripts/hub.py check
```

Fix what `check` reports, including problems in files you did not change. Run `python3 -I -m unittest discover -s scripts` only if you changed `scripts/`.

6. **Ship.** `git add` by explicit path, commit with a conventional message such as `docs(garden-sensors): record the first reading`, then `git push`. The push hook runs `check`, the privacy scan and a secret scan. Never bypass it. If `check` stops you, fix what it reports. If a scan stops you, see "If private details get in".
7. **Tell the user where it went.** After the push, reply in the same chat. Give each page its own two lines:

```text
Saved: hub > projects > garden-sensors.md (updated)
Find it with: garden sensors, soil moisture, mqtt
```

Take the find words from the page's title and aliases, so the user's next search uses words the page holds. If the push failed, say the save is not done.

## Writing rules

- **Link, never copy.** Before writing a fact, ask if it already has a home. If it does, write a link. `check` fails when the same sentence or table cell appears on two pages. It cannot catch the same fact in different words, so that part is on you.
- **Replace current state.** Status, next steps and picks show only what is true now. Edit them in place, and update the `status:` field when the state changes. History lives in Git, so do not add dated status entries. When a pick changes, move the old one to Alternatives.
- **Decisions are the exception.** Never rewrite or delete an accepted decision. To change one, create a new decision, set the old one to `status: superseded` and add a link to its replacement at the top. A decision can be linked from any number of pages.
- **Keep pages short.** One subject per page. Split a page near 150 lines.
- **Mark what you know.** Write `unverified` beside anything not checked. Put unresolved items in `## Open questions`. Never invent an answer or a confirmation.
- **Only the developer marks a concept `understood`.** Agents can set `to-learn` or `learning`.
- **In a `learned/` page,** the explanation goes under `## What I understand so far`. `## Lesson` holds only a link to a lesson you keep elsewhere, or `none yet`.
- **Use absolute dates.** Write `2026-11-05`, never "last week".
- **Add aliases.** List other names people would search for in `aliases`, so the next agent finds the page. Include the words the user used when asking to save.
- **On conflict, trust the newest verified fact.** Fix the page, and tell the user if the conflict changes a decision.
- **Keep the voice plain.** Short sentences. No em dashes.

## Filing the inbox

When asked to tidy the inbox, read each file in `inbox/` here and in the `hub-inbox` repo's `inbox/`, where chat apps save notes. Keep a clone of `hub-inbox` beside this repo, and pull it first.

1. Run the privacy scan on each note before routing it: `python3 -I ~/.agents/skills/privacy-scan/scripts/scan.py --path <note>`. If it reports anything, stop and tell the user. Never copy a flagged detail into a page.
2. Route the note with the table above, and update or create the right page.
3. Delete the note: here, in the same commit as the page change; in `hub-inbox`, with `git rm`, a commit and a push there.
4. Tell the user where each note went, as in step 7 of "How to write". Start each entry with the note's name.

Ask the user only when the meaning is unclear.

## Page types

Every page starts with frontmatter. `new` adds it from `templates/`.

```yaml
---
title: Garden sensors
type: project
status: active
summary: One line that appears in INDEX.md.
aliases: [soil sensors, garden monitor]
updated: 2026-11-05
---
```

| Type | Folder | Status values | Required sections |
|---|---|---|---|
| `project` | `projects/` | idea, active, paused, done, dropped | Goal, Status, Decisions, Next steps, Open questions |
| `decision` | `decisions/` | proposed, accepted, superseded | Context, Decision, Consequences, Alternatives |
| `tool` | `tools/` | current, stale | Use this, Alternatives, Notes |
| `learned` | `learned/` | to-learn, learning, understood | Why it came up, What I understand so far, Lesson |

`INDEX.md` is generated by `hub.py index`. Never edit it by hand.

## Never in this repo

Agents save only what stays safe if this repo leaks.

- Secrets of any kind.
- Employer or client names, their project or product names, domains, internal URLs, org or record IDs, people's names, client data, code or ticket text.
- Work account names.
- Any detail distinctive enough to point to a business.

Turn work into a general lesson, with invented examples: "a payment webhook failed its handshake", without saying whose. If it cannot be made anonymous, leave it out. Personal client projects and other private terms use one fixed code name here, such as a plant or bird name from the scan's word list. The privacy scan prints it with each hit, from the private `~/.config/privacy-scan/terms.txt` (`<term> = <CodeName>` per line, kept the same on every device). A hit with no code name gets a neutral form. When the push review lists a new name, follow the `privacy-scan` skill: the user decides, and `privacy.py decide` records it. Your own pet projects and personal account can be named.

## If private details get in

Stop and tell the user at once. If it is a secret, tell them to change it.

- **Not pushed yet:** a later commit that removes the detail is not enough, because the first commit would still go up. Run `git reset --soft @{u}`, or ask the user if this is the first push. Then remove the detail and commit again.
- **Already pushed:** remove the detail from the current files, then let the user decide about Git history. Never rewrite pushed history unless the user asks.

Phone and cloud sessions have no push hook. The next laptop push scans the whole repo and catches what got through. A laptop without the scan tools refuses to push.

## Git

- Push to `main`. If your session must work on its own branch, as some cloud sessions do, push that branch and tell the user it waits for a laptop to merge it.
- To merge such a branch on a laptop: `git merge origin/<branch>`, run `hub.py index` and `check`, then push. The push hook scans it. Delete the remote branch only if the user agrees.
- Never merge `search-index`, and never use `--allow-unrelated-histories`. CI rebuilds that branch from `main` on every push, for chat-app search. `check` fails if its files reach `main`.
- If `git pull --rebase --autostash` stops on a conflict, resolve it as below. Never discard changes you did not make.
- If your own stashed changes conflict after the pull finishes, fix the files and run `git add` on them. No `rebase --continue` is needed, and Git keeps the stash until you run `git stash drop`, which is safe only after checking your edits are all there.
- If `INDEX.md` conflicts, keep either side, run `hub.py index`, then `git add INDEX.md` and `git rebase --continue`.
- If a page conflicts, keep every fact that is still true, fix the markers, `git add` the page and run `git rebase --continue`. Ask the user if two facts contradict each other.
- If a push is rejected, pull again and retry.
- Commit only the files for this task, plus any repairs `check` asked for.

## Worked examples

**"The first soil reading came through."** Search finds `projects/garden-sensors.md`. Update its Status there. No new page.

**"We chose MQTT over HTTP for sensor messages, because it handles flaky Wi-Fi."** This is a choice with reasons. Search first. If there is no decision on it, run `new decision`, write the reasons and link it from `projects/garden-sensors.md` under Decisions. Then set MQTT as the pick in `tools/messaging.md` with a link to the decision.

**"I used row locks at work and could not explain them."** Search for `row locks`. Create or update `learned/row-locks.md` with a general explanation. Leave out the client, the ticket and the code.
