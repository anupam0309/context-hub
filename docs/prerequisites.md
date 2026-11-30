# Prerequisites

Collect these before [SETUP.md](../SETUP.md) step 1. `./setup.sh doctor` checks the tools for you.

## Accounts

| Item | Why | Notes |
|---|---|---|
| GitHub account | Holds your private hub and inbox repos, and the approve page | Free. Create one at <https://github.com/signup> if needed. |
| Supabase account | Runs the connector and its sign-in | Free plan, no card. Step 4 walks through sign-up. |
| A chat app that allows custom connectors | Claude, ChatGPT or Gemini on the web, reaching your hub | Custom connectors depend on your plan in each app. Check the app's own help pages. |
| Cloudflare account (optional) | Only if you host the approve page on Cloudflare Pages | GitHub Pages is the default and needs no extra account. |

## Tools

| Tool | Why | Get it |
|---|---|---|
| Git (Git Bash on Windows) | Clones and pushes your repos. Git Bash runs `setup.sh` on Windows. | <https://git-scm.com/downloads> |
| GitHub CLI, `gh` | Creates repos, clones them, sets variables | <https://cli.github.com> |
| Node.js 20 or newer, with npm | Builds and tests the connector and approve page; runs the Supabase CLI through `npx` | <https://nodejs.org> |
| Python 3.9 or newer | The hub's `hub.py`, the agent kit and the privacy scan. Standard library only. | <https://www.python.org/downloads/> |
| curl | The doctor's checks | Comes with Git Bash and macOS |
| gitleaks | The push hook's secret scan | <https://github.com/gitleaks/gitleaks#installing> |
| A laptop agent (recommended) | Walks you through setup with [SETUP-AGENT.md](../SETUP-AGENT.md) | Claude Code is the tested path for v0.1 and needs a paid Claude plan. Codex and Copilot CLI are not tested yet. |
| `claude` CLI (for the push hook) | The privacy scan's model review runs a small model through it | Comes with Claude Code |

The Supabase CLI and Wrangler (for Cloudflare) run through `npx` at pinned versions, so you do not install them yourself.

### Install the tools

Windows, in Terminal or PowerShell (Git Bash comes with Git). Close and reopen the terminal afterwards:

```powershell
winget install -e --id Git.Git
winget install -e --id GitHub.cli
winget install -e --id OpenJS.NodeJS.LTS
winget install -e --id Python.Python.3.13
winget install -e --id Gitleaks.Gitleaks
```

macOS, in Terminal, with [Homebrew](https://brew.sh):

```bash
brew install git gh node python gitleaks
```

### Windows notes

- Run everything in **Git Bash**, not PowerShell or Command Prompt.
- Turn on **Developer Mode** (search "Developer settings" in Start) before step 11. The agent kit installs links, and Windows allows them only with Developer Mode or from an administrator terminal. The installer asks Git Bash for real links itself.
- If `python3 --version` fails in Git Bash but `python --version` works, that is fine: `setup.sh` uses whichever works. The agent kit's hooks call `python3`, so if it is missing, turn off the Microsoft Store "App execution alias" for Python, or add a `python3` alias.
- If `gh` or `node` is not found after installing, close and reopen Git Bash.

### macOS notes

- Run everything in **Terminal**.
- No extra settings are needed. Links and `python3` work as installed.
