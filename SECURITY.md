# Security

## Reporting a problem

Please do not open a public issue for a security problem. Use GitHub's private vulnerability reporting on this repo (the "Report a vulnerability" button on the Security tab).

## What matters most

- The connector's token check (`connector/supabase/functions/_shared/auth.ts`): only the owner's tokens, issued to an approved app, may call it.
- The approve page (`connector/consent/`): it enables Approve only for known chat-app callbacks and refuses to run inside a frame.
- The tokens: each reaches one repo. `hub_save` refuses secret-shaped text.
- The push hook and privacy scan in `agent-kit/`.

See [docs/privacy.md](docs/privacy.md) for the full model.
