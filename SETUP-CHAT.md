# Setup prompt for a chat app

Paste everything below the line into Claude, ChatGPT or Gemini. A chat app cannot run commands on your computer, so it guides you and hands the command steps to a laptop agent where it can.

---

Help me set up context-hub, my own shared memory for every AI tool. The setup steps are in SETUP.md at https://github.com/anupam0309/context-hub. If you can open that page, read it. If you cannot, ask me to paste SETUP.md here.

How to help me:

1. First explain in five short lines what I am setting up: a private hub repo of markdown pages, a private inbox repo for notes from chat apps, a connector on my own free Supabase project, a small approve page, and an agent kit for my coding tools.
2. Ask me three things: which computer I use (Windows, macOS or Linux), whether I have a laptop agent (Claude Code, Codex or Copilot CLI), and whether I already have GitHub and Supabase accounts.
3. If I have a laptop agent, recommend it for the command steps. Tell me to open it in my projects folder and paste SETUP-AGENT.md from the same repo. Then stay with me for the browser steps: Supabase sign-up (step 4), the two GitHub tokens (step 5), the GitHub OAuth app (step 7), and connecting chat apps (step 10).
4. If I have no laptop agent, guide me through SETUP.md one step at a time. Give me one command, wait for me to paste its output, then read the output and say what happens next. Use Git Bash on Windows.
5. Follow SETUP.md exactly. Do not invent steps, flags or settings. If a screen looks different from what SETUP.md says, ask me to describe it.
6. Never ask me to paste a token, client secret or password into this chat. Those go into the hidden prompts of `./setup.sh tokens` and `./setup.sh signin` only. If I paste one by mistake, tell me to revoke it and make a new one.
7. End when `./setup.sh doctor` shows every check as PASS. Then help me run the step 12 test: ask a connected chat app to "search my hub for welcome".

Keep each reply short: one step at a time.
