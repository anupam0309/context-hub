# Building the term list

The model review finds most names on its own, and `privacy.py decide` records what the user says
about each. Add terms by hand only when you already know them, for example after work on a real
org, so the fixed scan stops them even if the model misses one.

## Sources

| Source | What to take |
| --- | --- |
| The user's own words and pastes | Client and project names, system names, people, internal app or flow names, record and object names unique to the client (custom objects, platform events, rule names) |
| Connected platforms you queried | Organization name and ID, environment names and IDs, app and deployment names, private-space names, public URLs and their host hashes (for Anypoint: `whoami`, `list_environments`, `list_apps`; similar for Salesforce, cloud consoles) |
| Identities | Usernames, emails and their domains for the operator and anyone in logs or audit records; integration and run-as user names |
| Hosts and tenants | Salesforce My Domain, Workday tenant, CloudHub app hosts, internal domains, VPN or private hostnames |
| Local context | Names in plan files, branch names, scratch folders and session titles that came from a client |

## Where to put them

- Durable terms for this machine: write them to a scratch file with a file tool, one per line in the
  format the skill's table shows, then run `privacy.py add --from <scratch-file>` and delete the file.
  A bare line is flagged and gets a neutral form; add ` = <CodeName>` only when the user gives one.
- One-off terms for this task: a scratchpad file, passed with `--terms`. A task file always flags, even
  a term the user's file allows.
- A repo's own list: a gitignored `.identifier-denylist`, loaded automatically. Confirm it is ignored
  (`git check-ignore -v .identifier-denylist`) before writing to it.

## What to add, and how

- One term per line; `#` starts a comment. Matching is case-insensitive.
- Add the distinctive form and its variants: the full name, its prefix used in app names
  (`<prefix>-`), its abbreviation when that is not a common word, and IDs as written (UUIDs,
  org IDs, host hashes).
- Do not add generic words (product names you publish, public vendor names, connector names): they
  bury real hits in noise.
- Never echo the list to the transcript. Write it with a file tool, and count it rather than print it.
