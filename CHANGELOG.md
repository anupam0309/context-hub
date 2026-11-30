# Changelog

## 0.1.0 (unreleased)

- First release: the hub and inbox templates, the MCP connector with a GitHub Pages approve page (Cloudflare Pages optional), the agent kit, `setup.sh` with `doctor`, and three ways to set up.
- Tested path (2026-11-29): Windows with Git Bash, Claude Code, GitHub Pages, and Claude, ChatGPT and Gemini on the web.
- Fixed from that run: Windows setup, the approve page build and its owner view, sign-in settings, and the agent kit install.
- Claude Code commits as you. The agent kit's `settings.json` sets `attribution` to hide the co-author line in commits and the "Generated with" line in pull requests. The command guard still blocks a `git commit` command that carries them, as a backstop.
