# Set up context-hub

This is the one list of setup steps. [SETUP-AGENT.md](SETUP-AGENT.md) and [SETUP-CHAT.md](SETUP-CHAT.md) are prompts that walk you through this same list.

- **Time:** we measure it on the first recorded run. Until then, plan for an hour.
- **Where:** Git Bash on Windows, or Terminal on macOS or Linux. Run every command from your `context-hub` folder.
- **Checks:** every step ends with a check. `./setup.sh doctor` runs all of them at once and names the first thing to fix.
- **Secrets:** tokens and keys go into hidden prompts or into Supabase. Never into `config`, a chat, a commit or a screenshot.

Steps in other services (GitHub and Supabase screens) are written from their current screens. A step marked *(to verify)* gets checked on the first recorded run.

## 1. Install the tools

Install what [docs/prerequisites.md](docs/prerequisites.md) lists: Git (Git Bash on Windows), the GitHub CLI `gh`, Node.js 20 or newer, Python 3.9 or newer, and gitleaks. A laptop agent such as Claude Code is the easiest way through the rest.

You need a GitHub account. If you do not have one, create it at <https://github.com/signup>.

**Check:** `git --version`, `gh --version`, `node --version` and `python3 --version` (or `python --version`) all print a version.

## 2. Get context-hub and sign in to GitHub

```bash
gh auth login
gh repo clone anupam0309/context-hub
cd context-hub
```

Pick the folder where you keep projects first. `setup.sh` puts your hub and inbox clones next to `context-hub`.

Git also needs a name and an email for your commits. If you have never set them, do it now. GitHub's private address works, so your real email stays out of your commits: find it on GitHub under **Settings**, **Emails**.

```bash
git config --global user.name "Your Name"
git config --global user.email "ID+username@users.noreply.github.com"
```

**Check:** `gh auth status` says you are logged in, and `git config --global user.email` prints your address.

## 3. Create your hub and inbox

```bash
./setup.sh init
```

This copies `config.example` to `config` and fills in your GitHub username. It creates two **private** repos from the templates, `hub` and `hub-inbox`, and clones them next to `context-hub`. To use other names, edit `HUB_REPO` and `INBOX_REPO` in `config` first. Set `TIME_ZONE` there too, for example `Europe/London`.

**Check:** `./setup.sh doctor` shows step 3 as PASS.

## 4. Create a Supabase project

Supabase runs the connector and its sign-in, on the free plan.

<!-- screenshot: step-4 supabase sign-up, new project form, project URL -->

1. Sign up at <https://supabase.com/dashboard/sign-up>. Signing up with GitHub is fine.
2. Click **New project**. Name it `hub`, choose a strong database password (keep it in your password manager; setup does not need it), pick the region nearest you, and keep the **Free** plan. Click **Create new project** and wait until it is ready.
3. Copy the project ref: the 20 letters and digits after `/project/` in the dashboard address.

```bash
./setup.sh supabase <your-project-ref>
```

The first time, the command asks you to press Enter, then opens a browser to sign the Supabase CLI in. Copy the verification code the page shows, type it into the terminal and press Enter. This needs your own terminal window: a coding agent's shell cannot answer the prompts. Setup then reads the project's publishable key, which is public by design, and writes both into `config`.

**Check:** `./setup.sh doctor` shows step 4 as PASS.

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

## 6. Publish the approve page

When a chat app connects, you approve it on a small page you own.

```bash
./setup.sh approve-page
```

By default this creates a **public** repo, `hub-approve`, holding only that page, and turns on GitHub Pages. It is free, and no card is needed. The page holds your Supabase address and publishable key, both public by design, and nothing else.

GitHub Pages cannot send security headers, so the page blocks framing itself. For stricter headers, set `APPROVE_HOST=cloudflare-pages` and `CLOUDFLARE_PROJECT` in `config` first. You need a Cloudflare account for that.

**Check:** after a minute or two, `./setup.sh doctor` shows step 6 as PASS, and the address it prints opens a page titled "Hub access".

## 7. Turn on GitHub sign-in

The approve page signs you in with GitHub, through an OAuth app you create.

<!-- screenshot: step-7 new OAuth app form, client secret -->

1. Run `./setup.sh signin`. It prints two addresses and waits.
2. On GitHub: **Settings**, **Developer settings**, **OAuth Apps**, **New OAuth App**. Name it `My hub`, paste the **Homepage URL** and **Authorization callback URL** that setup printed, and click **Register application**.
3. Click **Generate a new client secret**.
4. Back in the terminal, paste the **Client ID**, then the **client secret** (hidden).

Setup then pushes the sign-in settings to Supabase: GitHub as the only sign-in, the approve page as the only redirect, and the OAuth server on. Sign-ups stay on until step 9.

**Check:** the command ends with "GitHub sign-in is on".

## 8. Deploy the connector

```bash
./setup.sh deploy
```

This runs the connector's tests, deploys it to your Supabase project, and sets two variables on your hub repo so a weekly job keeps the free project awake.

**Check:** `./setup.sh doctor` shows step 8 as PASS twice: the connector answers, and it refuses a call without sign-in.

## 9. Make it answer only to you

1. Open the approve page address with `/consent` at the end. Click **Sign in with GitHub** and authorize your app. The page shows your user id.
2. Run `./setup.sh owner <your-user-id>`.
3. In Supabase: **Authentication**, **Sign In / Providers**, turn off **Allow new users to sign up**, and **Save**. *(to verify)*

<!-- screenshot: step-9 approve page with user id, sign-ups switch -->

**Check:** `./setup.sh doctor` shows step 9 as PASS.

## 10. Connect your chat apps

Do this once per app: Claude, ChatGPT or Gemini on the web. Your connector address is your Supabase address followed by `/functions/v1/hub/mcp`; `./setup.sh deploy` printed it.

1. In Supabase: **Authentication**, **OAuth Server**, turn on **dynamic registration**. *(to verify)*
2. In the chat app, add a custom connector with your connector address and click connect. *(to verify for each app)*
   - Claude: **Settings**, **Connectors**, **Add custom connector**.
   - ChatGPT: **Settings**, **Apps and connectors**, then create a connector. Some plans need developer mode turned on first.
   - Gemini: add it from the connectors or extensions settings, where your plan offers custom connectors.
3. The approve page opens. Sign in, check that the app name and the "Sends you back to" address belong to that app, and click **Approve**. The app should now list four tools: `hub_index`, `hub_read`, `hub_search` and `hub_save`.
4. In Supabase, turn **dynamic registration** off again.
5. In Supabase: **Authentication**, **OAuth Apps**. Delete older copies of the app you just connected, and any entry you do not recognise.

<!-- screenshot: step-10 connector form per app, approve page, tools list -->

**Check:** ask the chat app "search my hub for welcome". It finds the Getting started page.

## 11. Install the agent kit

```bash
./setup.sh agent-kit
```

This links the starter rules, the skills (`hub`, `privacy-scan`, `review-adversarially`), two review agents and a command guard into Claude Code, Codex, Copilot, Gemini CLI and Antigravity. It also turns on the shared push hook for your hub and inbox. It shows what would change and asks first. Any file it replaces is backed up under `~/.local/state/context-hub/backup`.

Claude Code reads the command guard from `settings.json` in its profile folder (`~/.claude`). If that file does not exist, the installer creates it. If it exists, the installer leaves it alone. Run `./setup.sh agent-kit` again: its first listing prints the entry to add. Add it yourself, or ask your laptop agent to merge it, then run the check again.

**Check:** `./setup.sh doctor` shows step 11 as PASS.

## 12. Final check

```bash
./setup.sh doctor
```

Every line should say PASS. Then, from your laptop agent, ask "what's in my hub?", and from a chat app, ask it to save a note to your hub. The note lands in `hub-inbox`. Ask a laptop agent to "tidy the hub inbox" to file it.

Something failed? See [docs/troubleshooting.md](docs/troubleshooting.md), or open an issue with the "Setup failed at step N" template.
