# Architecture

context-hub has three parts: the **hub**, the **connector** and the **agent kit**. Each one is plain files and small programs you own.

![How it works](media/architecture.svg)

## The hub

A private GitHub repo of markdown pages, made from `hub-template/`. It follows the [LLM Wiki pattern](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f): agents keep a set of linked pages up to date as new facts arrive, so later questions read finished pages instead of raw notes.

![Folder structure](media/folders.svg)

- `AGENTS.md` is the schema: where each kind of fact goes, how to write a page, and how to check it. `CLAUDE.md` and `GEMINI.md` are copies for tools that read those names.
- `INDEX.md` lists every page with its status and a one-line summary. `hub.py index` writes it.
- Pages live in four folders: `projects/`, `decisions/`, `tools/` and `learned/`. Each starts with a short header: title, type, status, summary, aliases and date.
- `hub.py check` is the lint: required sections, valid statuses, broken links, duplicate sentences across pages, names already used. CI runs it on every push.
- `inbox/` holds quick thoughts until they are filed.

## Fast retrieval

![Retrieval path](media/retrieval.svg)

- **Laptop agents** read `INDEX.md` first, then open only the pages they need. `hub.py find <words>` ranks pages with SQLite's full-text search (BM25).
- **Chat apps** call `hub_search` on the connector. The hub's CI builds a word index on every push and keeps it on a separate `search-index` branch, so the connector reads a few small files, not the whole hub. Results match `hub.py find`.
- `hub_read` opens one page. `hub_index` returns `INDEX.md`.

## Saving, and the privacy gate

![Save path](media/save-path.svg)

- A **laptop agent** writes pages, runs `hub.py index` and `check`, then pushes. The shared push hook runs the privacy gate: a fixed scan for your private terms, patterns and secrets, then a small model that lists names nobody listed yet.
- A **chat app** calls `hub_save`. The note goes to the separate `hub-inbox` repo, never to the hub. A laptop agent later scans each note and files it into the right page.

## The connector

A remote MCP server: the open standard chat apps use to call outside tools. It runs as a Supabase Edge Function in your own project (`connector/`).

| Tool | Does |
|---|---|
| `hub_index` | Returns `INDEX.md` |
| `hub_read` | Returns one page |
| `hub_search` | Ranked search over the hub's index branch |
| `hub_save` | Adds one note to `hub-inbox`. Never overwrites. Refuses secret-shaped text. 20 notes a day. |

Sign-in uses Supabase Auth's OAuth 2.1 server with GitHub as the only provider. You approve each chat app on your approve page. See [privacy.md](privacy.md) for every check.

## The agent kit

`agent-kit/install.sh` links one rules file, three skills (`hub`, `privacy-scan`, `review-adversarially`), two review agents and a command guard into each coding tool. Each tool reads them from a different place:

| Tool | Rules | Skills | Status in v0.1 |
|---|---|---|---|
| Claude Code | `~/.claude/CLAUDE.md` | `~/.claude/skills` | Tested path |
| Codex | `~/.codex/AGENTS.md` | `~/.agents/skills` | Not tested yet |
| Copilot CLI | `~/.copilot/copilot-instructions.md` | `~/.agents/skills` | Not tested yet |
| Gemini CLI | `~/.gemini/GEMINI.md` | `~/.agents/skills` | Not tested yet |
| Antigravity | `~/.gemini/GEMINI.md` | `~/.gemini/config/skills` | Not tested yet |

When the installer creates Claude Code's `settings.json`, it also sets `attribution` there, so commits and pull requests get no Claude Code lines. An existing `settings.json` is only checked, never edited.

## Settings

Every personal value lives in one file, `config`, made from `config.example`: your GitHub username, repo names, Supabase project, time zone and approve page address. `connector/scripts/settings.mjs` turns it into the connector's settings and Supabase's `config.toml`. Secrets never go in `config`: the two tokens and your user id are Supabase function secrets.
