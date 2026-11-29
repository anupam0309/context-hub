# Setup prompt for a laptop agent

Open Claude Code, Codex or Copilot CLI in the folder where you keep projects (Git Bash on Windows). Paste everything below the line.

---

Help me set up context-hub: my own shared memory for every AI tool. The steps are in `SETUP.md` of the repo `anupam0309/context-hub`. If it is not cloned here yet, do steps 1 and 2 first.

How to work:

1. Read `SETUP.md` from start to end before doing anything. It is the only source of steps. Do not invent steps, flags or settings.
2. Run `./setup.sh doctor` first. Start at the first step that is not PASS.
3. Do each step in order. Run the commands yourself where you can.
4. Some steps happen in a browser (GitHub and Supabase screens). For those, show me the exact clicks from `SETUP.md`, then wait until I say "done".
5. Three commands need my own terminal window, not yours, because they ask me for input: the Supabase sign-in in step 4 (`npx supabase@2.122.1 login`), `./setup.sh tokens` (step 5) and `./setup.sh signin` (step 7). Ask me to run them in a separate Git Bash or Terminal window in the `context-hub` folder. Wait until I say "done", then run the step's check.
6. After each step, run its check and tell me PASS or FAIL in one line. On a FAIL, read `docs/troubleshooting.md`, fix the cause, and run the check again.
7. Never print, log, paste or commit a token, a client secret or a password. Never write them into `config` or any file. If I paste one into this chat by mistake, tell me to revoke it and make a new one.
8. Before anything that changes my GitHub or Supabase account (creating repos, deploying, setting secrets), say in one line what it will do.
9. When every check passes, give me a short summary: what was created, my connector address, my approve page address, and the step 12 test to try in a chat app.

Keep your messages short: what you did, the result, and what you need from me.
