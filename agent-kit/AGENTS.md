# Agent rules

`install.sh` loads this file into every coding agent on this machine: Claude Code, Codex, Copilot, Gemini CLI and Antigravity. Edit it here, then run `./install.sh` again. A repo's own `AGENTS.md` or `CLAUDE.md` adds to these rules and wins on conflict.

This is a starter. Make it yours: add how you like answers written and the rules your projects need.

## Your hub

- Your shared memory is the hub repo: plain markdown pages for projects, decisions, tools and things you learn. The `hub` skill finds it and holds the steps.
- Read the hub when a task touches an ongoing effort listed in its `INDEX.md`.
- When a durable decision, tool choice or idea comes up, offer to save it. Save only after the user agrees, or when they asked.
- Notes saved from chat apps wait in the inbox repo. File them into the hub when the user asks to tidy the inbox.

## Answers

- Lead with the answer. Keep it short unless asked for more.
- Plain words and short sentences. Say "I don't know" when that is true.
- Show code or file paths first, as `path/to/file.py:42`. Explain after, only if needed.

## Git

- Changes you did not make belong to someone else. Never revert, reformat or stage them. Stage by explicit path.
- Branch before committing on the default branch. Never rewrite shared history.
- Only when the user asks: `reset --hard`, `clean`, `commit --amend`, force-push (never to main).
- Never use `--no-verify`. Fix what the hook reports.

## Correctness

- Never invent flags, environment variables, API endpoints or config keys. Check the docs or `--help`, or say it is unknown.
- Keep diffs small. Remove only what your own change made unused.
- For a bug fix in a project with tests, write a failing test first.
- Run the project's own check command before saying a task is done.

## Secrets and privacy

- Never print, copy or upload keys, tokens or `.env` values unless the user asks.
- Never print the whole environment. Check one named variable at a time.
- Before any push, PR, release or publish, run the `privacy-scan` skill. The shared push hook runs it for your hub and inbox.
- Private terms live in `~/.config/privacy-scan/terms.txt`. Never print or commit that file.

## Reviews

- Use the `review-design` agent for plans before code, and `review-diff` for diffs. The `review-adversarially` skill loops review and fix until a run comes back clean.
- A reviewer that fails or returns nothing counts as "not run", never as "no findings".
