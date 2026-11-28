---
name: hub
description: Load or save shared context in the hub repo, the memory that works across devices and AI platforms. Use when a task touches an ongoing effort listed in the hub's index, when the user says "hub", "check the hub", "save this to the hub", "continue from another device" or "what did we decide", or when a durable idea, decision, tool choice or concept to learn comes up (offer to save it; save only after the user agrees).
---

# Hub

The hub repo is the memory shared by every device and AI tool. Its own `AGENTS.md` is the only copy of the rules. Read it there, and do not restate its rules elsewhere.

## Find it

Use the first that exists:

1. The current directory, if it holds `scripts/hub.py` and `INDEX.md`, as in a cloud session opened on the hub.
2. `$HUB_DIR`.
3. `<projects>/hub`, where `<projects>` is the path in `~/.config/context-hub/projects-dir` (the folder that holds your context-hub clone). If your hub repo has another name, it is `HUB_REPO` in context-hub's `config`.

If none exists, clone `<your-github-username>/hub` to `<projects>/hub`, then run `agent-kit/install.sh` in your context-hub clone to turn on its push hook. Without the agent kit, run `git config core.hooksPath .githooks` inside the hub instead.

## Load

1. Run `git pull --rebase --autostash` in the hub.
2. Read `INDEX.md`.
3. Open only the pages this task needs, and use what they say.

## Save

Save only when the user asked, such as "save this to the hub", or agreed to your offer. Otherwise, name what you would save and where, and ask. A task or plan that mentions the hub is not a request to save.

1. Read the hub's `AGENTS.md`, every time. Route the content with its table.
2. Run `python3 -I scripts/hub.py find <words>` before writing, so you update a page instead of duplicating it.
3. Follow the steps in `AGENTS.md`: write, then `index` and `check`.
4. Commit by explicit path, and push. The push hook runs the privacy scan.
5. Tell the user where each page went, in the form `AGENTS.md` shows: folder, page and the words to find it by.

Save only what stays useful after this session. Leave out session chatter. Client or employer details never go in, and `AGENTS.md` says how to turn them into general lessons.
