# Contributing

Thanks for helping. Small, focused changes are easiest to review.

## Before you open a pull request

- Run the checks for the part you changed:
  - Connector: `cd connector && npm ci && npm run check`
  - Hub template: `cd hub-template && python3 -I scripts/hub.py check`
  - Every Python test (hub template, agent kit, setup): `python3 -I scripts/run_tests.py`
  - Doc links: `python3 -I scripts/check_links.py`
- Keep personal values out: no real usernames, project refs, URLs, emails or time zones. They belong in your own `config`, never in the repo.
- Write docs in short sentences and plain words.

## Reporting a setup problem

Open an issue with the "Setup failed at step N" template. Include the output of `./setup.sh doctor`, with anything private removed.

## Adding a tool to "Works with"

Run the whole setup with that tool, then open a pull request that updates the table in the README with the date and versions you used.
