# Set up context-hub

This is the one list of setup steps. [SETUP-AGENT.md](SETUP-AGENT.md) and [SETUP-CHAT.md](SETUP-CHAT.md) are prompts that walk you through this same list.

- **Time:** about 30 minutes.
- **Cost:** free. GitHub, Supabase and GitHub Pages on their free plans, no card needed.
- **Where:** Git Bash on Windows, or Terminal on macOS or Linux. Run every command from your `context-hub` folder.
- **Checks:** every step ends with a check. `./setup.sh doctor` runs all of them at once and names the first thing to fix.
- **Secrets:** tokens and keys go into hidden prompts or into Supabase. Never into `config`, a chat, a commit or a screenshot.

GitHub, Supabase and chat app screens were last checked on 2026-11-29. Their labels change now and then.

## Video

A silent, captioned walkthrough of these steps: <!-- VIDEO_URL -->link to follow. Its captions use the same step numbers. Waiting time is sped up. Private values appear as placeholders, such as `<you>` and `<project-ref>`. Steps done in a terminal appear as a card with the commands: follow this page for those.

| Time | Part | Shown as |
|---|---|---|
| 0:04 | What you are setting up | Screen |
| 0:34 | Steps 1 to 3: tools, sign-in, `init` | Card |
| 0:40 | Step 3: the two new repos | Screen |
| 0:44 | Step 4: Supabase project | Screen, then a card for the command |
| 1:23 | Step 5: first GitHub token | Screen, then a card for the second token, `tokens`, step 6 and `signin` |
| 2:20 | Step 7: GitHub OAuth app | Screen, then a card for step 8 |
| 2:58 | Step 9: approve page and sign-ups | Screen, then a card for `owner` |
| 3:30 | Step 10: connect Claude | Screen |
| 4:34 | Step 10: ChatGPT and Gemini | Card |
| 4:41 | Step 10: close registration | Screen |
| 4:52 | Steps 11 and 12 | Card |
| 5:01 | Demo: add a rule from the laptop | Screen |
| 5:21 | Demo: discuss and save in ChatGPT | Screen |
| 6:17 | Demo: save from Claude | Screen |
| 6:54 | Demo: empty the inbox | Screen |
| 7:30 | Demo: check in Gemini | Screen |

## Values you collect

Some steps give you a value that a later step needs. `<you>` is your GitHub username.

| Value | Where you get it | Where you use it |
|---|---|---|
| Project ref, `<project-ref>` | Step 4: the dashboard address, after `/project/` | The step 4 command. It is also part of the addresses in steps 7 and 8 |
| Two GitHub tokens | Step 5: GitHub shows each one once | Step 5: `./setup.sh tokens` |
| Approve page, `https://<you>.github.io/hub-approve` | Step 6: `./setup.sh approve-page` prints it | Step 7: **Homepage URL**. Step 9: open it with `/consent` at the end |
| Callback, `https://<project-ref>.supabase.co/auth/v1/callback` | Step 7: `./setup.sh signin` prints it, with the Homepage URL | Step 7: **Redirect URI** |
| Client ID and client secret | Step 7: your GitHub OAuth app page | Step 7: paste into the waiting `signin` command |
| User id | Step 9: the approve page shows it | Step 9: `./setup.sh owner` |
| Connector address, `https://<project-ref>.supabase.co/functions/v1/hub/mcp` | Step 8: `./setup.sh deploy` prints it | Step 10: every chat app |

The approve page address differs if you host it on Cloudflare Pages.

## 1. Install the tools

Install what [docs/prerequisites.md](docs/prerequisites.md) lists: Git (Git Bash on Windows), the GitHub CLI `gh`, Node.js 20 or newer, Python 3.9 or newer, and gitleaks. A laptop agent such as Claude Code is the easiest way through the rest.

You need a GitHub account. If you do not have one, create it at <https://github.com/signup>.

**Check:** `git --version`, `gh --version`, `node --version` and `python3 --version` (or `python --version`) all print a version.

*Video: card at 0:34.*

## 2. Get context-hub and sign in to GitHub

```bash
gh auth login --scopes workflow
gh repo clone anupam0309/context-hub
cd context-hub
```

The `workflow` scope lets setup push the workflow files in your hub.

Pick the folder where you keep projects first. `setup.sh` puts your hub and inbox clones next to `context-hub`.

Git also needs a name and an email for your commits. If you have never set them, do it now. GitHub's private address works, so your real email stays out of your commits: find it on GitHub under **Settings**, **Emails**.

```bash
git config --global user.name "Your Name"
git config --global user.email "ID+username@users.noreply.github.com"
```

**Check:** `gh auth status` says you are logged in, and `git config --global user.email` prints your address.

*Video: card at 0:34.*

## 3. Create your hub and inbox

```bash
./setup.sh init
```

This copies `config.example` to `config` and fills in your GitHub username. It creates two **private** repos from the templates, `hub` and `hub-inbox`, and clones them next to `context-hub`. To use other names, edit `HUB_REPO` and `INBOX_REPO` in `config` first. Set `TIME_ZONE` there too, for example `Europe/London`.

**Check:** `./setup.sh doctor` shows step 3 as PASS.

*Video: the command is on the card at 0:34, the result at 0:40.*

## 4. Create a Supabase project

Supabase runs the connector and its sign-in, on the free plan.

<!-- screenshot: step-4 supabase sign-up, new project form, project URL -->

1. Sign up at <https://supabase.com/dashboard/sign-up>. Signing up with GitHub is fine.
2. A new account first asks you to create an **organization**. Keep the **Free** plan.
3. Click **New project**. Name it `hub` and choose a strong database password. Keep it in your password manager; setup does not need it. If your browser offers to save it, that is your choice. Pick the region nearest you, because **Auto** can choose a far one. Click **Create new project** and wait until it is ready.
4. Copy the project ref: the 20 letters and digits after `/project/` in the dashboard address.

```bash
./setup.sh supabase <your-project-ref>
```

The first time, the command asks you to press Enter, then opens a browser to sign the Supabase CLI in. Copy the verification code the page shows, type it into the terminal and press Enter. This needs your own terminal window: a coding agent's shell cannot answer the prompts. Setup then reads the project's publishable key, which is public by design, and writes both into `config`.

**Check:** `./setup.sh doctor` shows step 4 as PASS.

*Video: 0:44. The video leaves the region on Auto.*

## 5. Make two GitHub tokens

The connector reads your hub with one token and writes notes to your inbox with another. Each token reaches only its own repo.

<!-- screenshot: step-5 fine-grained token form, repository access, permissions -->

On GitHub: your avatar, **Settings**, **Developer settings**, **Personal access tokens**, **Fine-grained tokens**, **Generate new token**.

| | Token 1 | Token 2 |
|---|---|---|
| Name | `hub read` | `hub inbox` |
| Repository access | Only select repositories: `hub` | Only select repositories: `hub-inbox` |
| Permissions, Contents | Read-only | Read and write |

Pick an expiry you will remember, for example a year. Copy each token when GitHub shows it; it is shown once. Then run this yourself, in your own terminal:

```bash
./setup.sh tokens
```

It asks for both tokens in hidden prompts, checks that each reaches only its own repo, and stores them as the connector's secrets in Supabase.

**Check:** `./setup.sh doctor` shows step 5 as PASS.

*Video: the first token at 1:23. The second token and the command are on the card at 2:12.*

## 6. Publish the approve page

When a chat app connects, you approve it on a small page you own.

```bash
./setup.sh approve-page
```

By default this creates a **public** repo, `hub-approve`, holding only that page, and turns on GitHub Pages. It is free, and no card is needed. The page holds your Supabase address and publishable key, both public by design, and nothing else.

GitHub Pages cannot send security headers, so the page blocks framing itself. For stricter headers, set `APPROVE_HOST=cloudflare-pages` and `CLOUDFLARE_PROJECT` in `config` first. You need a Cloudflare account for that.

**Check:** after a minute or two, `./setup.sh doctor` shows step 6 as PASS, and the address it prints opens a page titled "Hub access".

*Video: card at 2:12.*

## 7. Turn on GitHub sign-in

The approve page signs you in with GitHub, through an OAuth app you create.

<!-- screenshot: step-7 new OAuth app form, client secret -->

1. Run `./setup.sh signin`. It prints two addresses and waits.
2. On GitHub: **Settings**, **Developer settings**, **OAuth Apps**, **New OAuth App**. Name it `My hub`, paste the two addresses that setup printed into **Homepage URL** and **Redirect URI** (older screens call it **Authorization callback URL**), and click **Register application**.
3. Click **Generate a new client secret**.
4. Back in the terminal, paste the **Client ID**, then the **client secret** (hidden).

Setup then pushes the sign-in settings to Supabase: GitHub as the only sign-in, the approve page as the only redirect, and the OAuth server on. Sign-ups stay on until step 9.

**Check:** the command ends with "GitHub sign-in is on".

*Video: 2:20.*

## 8. Deploy the connector

```bash
./setup.sh deploy
```

This runs the connector's tests, deploys it to your Supabase project, and sets two variables on your hub repo so a weekly job keeps the free project awake.

**Check:** `./setup.sh doctor` shows step 8 as PASS twice: the connector answers, and it refuses a call without sign-in.

*Video: card at 2:51.*

## 9. Make it answer only to you

1. Open the approve page address with `/consent` at the end. Click **Sign in with GitHub** and authorize your app. The page shows **Your user id**. The video shows an older layout, where it sits on a **Client ID** line.
2. Run `./setup.sh owner <your-user-id>`.
3. In Supabase: **Authentication**, **Sign In / Providers**, turn off **Allow new users to sign up**, and **Save**.

<!-- screenshot: step-9 approve page with user id, sign-ups switch -->

**Check:** `./setup.sh doctor` shows step 9 as PASS.

*Video: 2:58.*

## 10. Connect your chat apps

Do this once per app: Claude, ChatGPT or Gemini on the web. Your connector address is your Supabase address followed by `/functions/v1/hub/mcp`; `./setup.sh deploy` printed it.

1. In Supabase: **Authentication**, **OAuth Server**, turn on **Allow Dynamic OAuth Apps**, confirm, and **Save**.
2. In the chat app, add a custom connector named `hub` with your connector address, accept the app's risk notice, and connect. Keep the default sign-in settings.
   - Claude: **Plugins**, **Add**, **Add custom connector**.
   - ChatGPT: **Plugins**, **Add**, **Add custom MCP server**. Some plans may need developer mode turned on first.
   - Gemini: **Customize**, **Connectors**, **Custom**.
3. The approve page opens. Sign in, check that the app name and the "Sends you back to" address belong to that app, and click **Approve**. The app should now list four tools: `hub_index`, `hub_read`, `hub_search` and `hub_save`.
4. In Supabase, turn **Allow Dynamic OAuth Apps** off again, and **Save**.
5. In Supabase: **Authentication**, **OAuth Apps**. Delete older copies of the app you just connected, and any entry you do not recognise.

<!-- screenshot: step-10 connector form per app, approve page, tools list -->

**Check:** ask the chat app "search my hub for welcome". It finds the Getting started page. In ChatGPT and Gemini, type `@hub` first to call your connector. Allow the tool when the app asks.

*Video: registration on and Claude at 3:30, ChatGPT and Gemini on the card at 4:34, registration off at 4:41.*

## 11. Install the agent kit

```bash
./setup.sh agent-kit
```

This links the starter rules, the skills (`hub`, `privacy-scan`, `review-adversarially`), two review agents and a command guard into Claude Code, Codex, Copilot, Gemini CLI and Antigravity. It also turns on the shared push hook for your hub and inbox. It shows what would change and asks first. Any file it replaces is backed up under `~/.local/state/context-hub/backup`.

Claude Code reads two kit settings from `settings.json` in its profile folder (`~/.claude`): the command guard, and `attribution`. The `attribution` entry turns off the co-author line Claude Code adds to commits, the "Generated with" line it adds to pull requests, and the session link, so Claude Code commits as you. The guard still blocks a `git commit` command that carries those lines. If that file does not exist, the installer creates it with both. If it exists, the installer leaves it alone. Run `./setup.sh agent-kit` again: its first listing prints the entry to add. Add it yourself, or ask your laptop agent to merge it, then run the check again.

**Check:** `./setup.sh doctor` shows step 11 as PASS.

*Video: card at 4:52.*

## 12. Final check

```bash
./setup.sh doctor
```

Every line should say PASS. Then, from your laptop agent, ask "what's in my hub?", and from a chat app, ask it to save a note to your hub. The note lands in `hub-inbox`. Ask a laptop agent to "tidy the hub inbox" to file it.

*Video: card at 4:52, then the whole loop from 5:01.*

Something failed? See [docs/troubleshooting.md](docs/troubleshooting.md), or open an issue with the "Setup failed at step N" template.
