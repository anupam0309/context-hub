# Privacy model

Your hub is your own context. These rules decide what can leave your machine and who can read it.

## Where your data lives

- **Hub:** a private GitHub repo you own. Only you, and agents you run, read it.
- **Inbox:** a second private repo. Chat apps can write notes here and nowhere else.
- **Connector:** runs in your own Supabase project. Nothing passes through a server run by anyone else.
- **Approve page:** a public page that holds only your Supabase address and publishable key. Both are public by design: Supabase's browser key does nothing without a signed-in user.

## Who can do what

| Who | Can read the hub | Can write the hub | Can write the inbox |
|---|---|---|---|
| You and your laptop agents | Yes | Yes, through the push hook | Yes |
| A chat app you connected | Yes, through the connector | No | Yes, one new note at a time, 20 a day |
| Anyone else | No | No | No |

- The connector checks every request: a valid token from your Supabase sign-in, for your user id only (`OWNER_USER_ID`), issued to an app you approved.
- Token 1 can only read `hub`. Token 2 can only read and write `hub-inbox`. `./setup.sh tokens` checks both before storing them.
- `hub_save` refuses text that looks like a secret.
- The approve page enables **Approve** only for Claude, ChatGPT or Gemini callbacks, refuses to run inside a frame, and signs itself out after each decision.

## The privacy gate

Every push from your laptop to your hub or inbox runs the shared push hook from the agent kit:

1. **Fixed scan:** your private terms (`~/.config/privacy-scan/terms.txt`), identifying patterns such as emails and IDs, and gitleaks for secrets. A hit stops the push.
2. **Model review:** a small model reads the outgoing text and lists anything else that could identify a person or company. You decide each one: replace it with a code name, remove it, or allow it.

Notes from chat apps skip your laptop at first, so the inbox's CI scans every push for secrets. A laptop agent runs the full scan on each note before filing it into the hub.

## Taking access away

- **One app:** Supabase, Authentication, OAuth Apps: delete it. Its current access token works until it expires (an hour by default).
- **Every app at once:** clear the `OWNER_USER_ID` secret. Every request then gets 403.
- **A leaked token:** revoke it on GitHub, make a new one, run `./setup.sh tokens` again.
