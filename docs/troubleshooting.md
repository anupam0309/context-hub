# Troubleshooting

Run `./setup.sh doctor` first. Fix the first FAIL it lists, then run it again.

| Symptom | Likely cause | Fix |
|---|---|---|
| `command not found` for `gh`, `node` or `python3` on Windows | The terminal opened before the install | Close and reopen Git Bash |
| `python3` fails, `python` works | Windows Store alias | Fine for `setup.sh`. For the hooks, see [prerequisites](prerequisites.md#windows-notes) |
| Step 3: "Git does not know your name and email yet" | Git has never been set up on this machine | Run the two commands it prints ([step 2](../SETUP.md#2-get-context-hub-and-sign-in-to-github)), then `./setup.sh init` again |
| Step 3: `gh repo create` fails | `gh` signed in to another account, or the name is taken | `gh auth status`; change `HUB_REPO` or `INBOX_REPO` in `config` |
| Step 4: the CLI asks you to log in again | Its login expired | `npx supabase@2.122.1 login` |
| Step 4: "Could not read the publishable key" | The CLI's output changed | Paste the key from Supabase, Project Settings, API Keys, when setup asks |
| Step 5: "expected 404" for a token | The token reaches both repos | Edit the token on GitHub: Only select repositories, one repo each |
| Step 6: the approve page answers 404 | GitHub Pages is still building | Wait two minutes, then run the doctor again |
| Step 7 or 9: the approve page says "redirect is not allowed" | The page address in `config` does not match Supabase's redirect list | Run `./setup.sh approve-page`, then `./setup.sh signin` again |
| Step 9: signing in gives "Signups not allowed" | Sign-ups were turned off too early | Turn on "Allow new users to sign up", sign in, then turn it off |
| Step 10: the app connects but lists no tools, or says 403 | `OWNER_USER_ID` is missing or not your id | Repeat step 9 |
| Step 10: "registration is disabled" in the app | Dynamic registration is off | Turn it on while connecting, then off again |
| Step 11: "cannot create links" on Windows | Developer Mode is off | Turn it on ([prerequisites](prerequisites.md#windows-notes)), then run `./setup.sh agent-kit` again |
| Step 11: `settings.json` "does not register" the guard or "does not hide commit, PR and session-link attribution" | You already had a `settings.json`, or it predates the `attribution` entry | Run `./setup.sh agent-kit`, add the entry its listing prints (your laptop agent can merge it), then run the doctor again |
| A chat app stops working after a week | The free Supabase project paused | Restore it from the Supabase dashboard; check the hub's keep-alive workflow ran |
| `git push` to your hub stops with privacy findings | The privacy gate found a term or a candidate | Follow the `privacy-scan` skill: replace, remove or allow each one |
| The push hook says gitleaks or the claude CLI is missing | A push hook tool is not installed | Install it ([prerequisites](prerequisites.md)) |

Still stuck? Open an issue with the "Setup failed at step N" template. Paste the doctor's output, and remove anything private first.
