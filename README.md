<!-- GitHub description: Your own memory for every AI tool: a Git and markdown wiki, a custom MCP server for chat apps, and rules every agent loads. -->

<p align="center"><img src="docs/media/banner.png" width="1200" alt="context-hub: every AI tool, plugged into one memory. Plain markdown in a Git repo you own."></p>

<p align="center">
<a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-111111"></a>
<a href="https://github.com/anupam0309/context-hub/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/anupam0309/context-hub/actions/workflows/ci.yml/badge.svg"></a>
<img alt="Version 0.1" src="https://img.shields.io/badge/version-0.1-D7392B">
</p>

**One memory for every AI tool you use.** Record a decision once, from any of your AI tools, and the others can look it up. Everything lives in private repos and a free Supabase project that you own.

**Free and open source.** The free plans of GitHub and Supabase run it, and setup takes about 30 minutes.

<p align="center"><a href="https://youtu.be/sz6JtrmxEro"><img src="docs/media/setup-video.jpg" width="640" alt="Watch the 8-minute setup walkthrough on YouTube: Claude, ChatGPT and Gemini plugged into one memory."></a></p>

<p align="center"><b><a href="https://youtu.be/sz6JtrmxEro">Watch the 8-minute setup walkthrough</a></b> · <a href="SETUP.md">Written guide</a></p>

## What it is

- **The hub:** a private wiki of markdown pages in Git: projects, decisions, tool choices and things you are learning. Every agent follows one rules file, so pages stay tidy.
- **The connector:** a custom MCP server, the plug-in standard chat apps use to call tools. It lets Claude, ChatGPT and Gemini search and read your hub, and save notes to a separate inbox.
- **The agent kit:** one rules file, a few skills and a command guard, loaded into Claude Code, Codex, Copilot, Gemini CLI and Antigravity. It includes a privacy gate that checks every push.

## How it works

<img src="docs/media/architecture.svg" width="1200" alt="Laptop agents read the hub from disk and push through a privacy gate. Chat apps reach the hub through your MCP connector on Supabase: they search and read the hub, and save notes only to a separate inbox repo.">

Details in [docs/architecture.md](docs/architecture.md).

## How information is stored

The hub follows the [LLM Wiki pattern](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f): agents keep a set of linked pages up to date as facts arrive, so later questions read finished pages instead of piles of notes.

<img src="docs/media/folders.svg" width="1200" alt="The hub's folders: AGENTS.md, INDEX.md, projects, decisions, tools, learned and inbox. Each page starts with a short header whose summary goes into INDEX.md.">

- **One home per fact.** Each fact lives on one page, and other pages link to it. The check fails when the same sentence appears twice.
- **An index of everything.** `INDEX.md` lists every page with its status and a one-line summary.
- **A schema agents follow.** `AGENTS.md` says where each kind of fact goes and how to write a page.
- **Lint on every push.** `hub.py check` catches missing sections, bad statuses, broken links and duplicate names.

## Fast retrieval

<img src="docs/media/retrieval.svg" width="1200" alt="A laptop agent reads INDEX.md and opens only the pages it needs. A chat app searches a small word index on a separate branch, then reads one page.">

- **On your laptop**, agents read the index first and open only the pages a task needs. `hub.py find` ranks pages with full-text search (BM25).
- **In a chat app**, `hub_search` reads a small word index that the hub's CI rebuilds on every push and keeps on a separate branch. It ranks pages the same way as `hub.py find`.

## Saving, and the privacy gate

<img src="docs/media/save-path.svg" width="1200" alt="A laptop agent writes a page, runs the checks and pushes through the privacy gate. A chat app saves a note to the inbox repo, which a laptop agent scans and files into the hub.">

- Every push from your laptop runs a fixed scan (your private terms, identifying patterns, secrets), then a small model that lists any other names. You decide each one.
- Chat apps can write only to the inbox repo. A laptop agent scans each note before filing it into the hub.

More in [docs/privacy.md](docs/privacy.md).

## Quickstart

You need a GitHub account, a Supabase account (free) and the tools in [docs/prerequisites.md](docs/prerequisites.md). Pick one way in:

1. **With a laptop agent (recommended).** Open Claude Code, Codex or Copilot CLI in your projects folder and paste [SETUP-AGENT.md](SETUP-AGENT.md). It runs the steps, stops for the browser steps, and checks each one.
2. **By hand.** Follow [SETUP.md](SETUP.md). Twelve numbered steps, each with a check.
3. **From a chat app.** Paste [SETUP-CHAT.md](SETUP-CHAT.md) into Claude, ChatGPT or Gemini. It guides the account steps and hands the commands to a laptop agent.

All three follow the same steps. At any point, `./setup.sh doctor` checks everything and names the first thing to fix.

```bash
gh repo clone anupam0309/context-hub
cd context-hub
./setup.sh doctor
```

## Works with

v0.1 is tested end to end on one path first. Other tools are listed once a run passes.

| | Status | Last checked |
|---|---|---|
| Laptop setup with Claude Code + GitHub Pages | Tested end to end. Claude Code needs a paid plan | 2026-11-29 |
| Claude, ChatGPT and Gemini on the web (free plans) | Connected and read the hub. Claude and ChatGPT also saved to the inbox | 2026-11-29 |
| Codex, Copilot CLI, Gemini CLI, Antigravity | Not tested yet | |
| Cloudflare Pages for the approve page | Not tested yet | |

## FAQ

**Why not use the memory built into ChatGPT or Claude?**
That memory stays inside one app, and you cannot see all of it or move it. Your hub is plain files you own, can read and edit, with the full history of every change.

**Why Git and markdown?**
Every AI tool reads them, every change is tracked, and nothing locks you in. You can open your hub in any editor.

**Why a separate inbox repo?**
Chat apps can write only to the inbox, never to the hub. A note reaches the hub only after a privacy scan on your laptop. If a chat app's access ever leaks, nobody can change your hub through it.

**What is MCP, and why a custom server?**
MCP is the open standard chat apps use to call outside tools. This server offers four tools: index, read, search and save. It reads only your hub, and writes only to your inbox.

**Is my data private?**
Yes. Your hub and inbox are private repos. The connector runs in your own Supabase project and answers only to your account. Each GitHub token reaches one repo.

**What does it cost?**
Nothing, on the free plans of GitHub, Supabase and GitHub Pages. The chat apps' free plans can add custom connectors. The laptop agent that walks you through setup (Claude Code, Codex or Antigravity) needs a paid plan.

**Do I need to be a developer?**
It helps. A laptop agent can walk you through every step, and the chat-app path works with more hand-holding.

**How long does setup take?**
About 30 minutes.

## Repo layout

| Folder | Holds |
|---|---|
| `hub-template/` | What your hub starts as: rules, scripts, templates, CI and a welcome page |
| `inbox-template/` | What your inbox starts as |
| `connector/` | The MCP server (a Supabase Edge Function) and the approve page |
| `agent-kit/` | Rules, skills, review agents, the command guard and the shared push hook |
| `setup.sh`, `config.example` | Setup steps and your one settings file |
| `docs/` | Prerequisites, architecture, privacy, troubleshooting |

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE).

Claude and Claude Code are trademarks of Anthropic. ChatGPT and Codex are trademarks of OpenAI. Antigravity and Gemini are trademarks of Google. Their names and logos appear only to show which tools context-hub works with. context-hub is not affiliated with or endorsed by any of them.
