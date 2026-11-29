#!/usr/bin/env bash
# Link the context-hub agent kit into every agent tool on this machine. Idempotent.
# Run ./install.sh --check first: it shows what would change. Files it replaces are moved to the backup dir.
#   ./install.sh           apply (existing files are moved to the backup dir first)
#   ./install.sh --check   report missing or wrong links, change nothing (exit 1 on drift)
#   ./install.sh --prune   remove links into this repo or the skill hub whose target was deleted
#
# Where each tool reads (from each tool's docs, checked 2026-11-04):
#   Claude Code    <profile>/CLAUDE.md, <profile>/skills, <profile>/agents, <profile>/hooks
#   Codex          ~/.codex/AGENTS.md, ~/.agents/skills, ~/.codex/agents/*.toml
#   Copilot        ~/.copilot/copilot-instructions.md, ~/.agents/skills, ~/.copilot/agents/*.agent.md (CLI and VS Code)
#   Gemini CLI     ~/.gemini/GEMINI.md, ~/.agents/skills
#   Antigravity    ~/.gemini/GEMINI.md, ~/.gemini/config/skills (it does not read ~/.agents/skills)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"   # the agent-kit folder
KIT="$(dirname "${ROOT}")"                                  # your context-hub clone
PROJECTS="$(dirname "${KIT}")"                              # the folder that holds your repos
HOME_DIR="${HOME}"
HUB="${HOME_DIR}/.agents/skills"                 # skill hub: our skills are linked here, npx skills installs here
ANTIGRAVITY="${HOME_DIR}/.gemini/config/skills"
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP="${HOME_DIR}/.local/state/context-hub/backup/${STAMP}"
# Third-party skills that ship a different build per tool: keep a tool's own copy instead of linking the hub's.
HARNESS_SPECIFIC=" "
MODE="apply"
case "${1:-}" in
  "") ;;
  --check) MODE="check" ;;
  --prune) MODE="prune" ;;
  *) printf 'usage: %s [--check|--prune]\n' "$0" >&2; exit 2 ;;
esac
DRIFT=0

# Claude Code profiles: ~/.claude plus any ~/.claude-<name> that Claude Code has used (it writes .claude.json there).
CLAUDE_DIRS=("${HOME_DIR}/.claude")
for d in "${HOME_DIR}"/.claude-*/; do
  [ -f "${d}.claude.json" ] && CLAUDE_DIRS+=("${d%/}")
done

say() { printf '%s\n' "$*"; }

backup() {
  local target="$1"
  mkdir -p "${BACKUP}"
  mv "${target}" "${BACKUP}/$(echo "${target#"${HOME_DIR}"/}" | tr '/' '_')"
  say "  backed up ${target}"
}

# link <source> <destination>
link() {
  local src="$1" dst="$2"
  if [ -L "${dst}" ] && [ "$(readlink "${dst}")" = "${src}" ]; then
    say "ok       ${dst}"
    return
  fi
  DRIFT=1
  if [ "${MODE}" = "check" ]; then
    say "DRIFT    ${dst} -> expected ${src}"
    return
  fi
  mkdir -p "$(dirname "${dst}")"
  if [ -e "${dst}" ] || [ -L "${dst}" ]; then backup "${dst}"; fi
  ln -s "${src}" "${dst}"
  say "linked   ${dst}"
}

# write_file <destination> <content>: a real file (Claude ignores a symlinked CLAUDE.md in some surfaces)
write_file() {
  local dst="$1" content="$2"
  if [ -f "${dst}" ] && [ ! -L "${dst}" ] && [ "$(cat "${dst}")" = "${content}" ]; then
    say "ok       ${dst}"
    return
  fi
  DRIFT=1
  if [ "${MODE}" = "check" ]; then
    say "DRIFT    ${dst} (content differs)"
    return
  fi
  mkdir -p "$(dirname "${dst}")"
  if [ -e "${dst}" ] || [ -L "${dst}" ]; then backup "${dst}"; fi
  printf '%s\n' "${content}" > "${dst}"
  say "wrote    ${dst}"
}

# skill_targets: every skills folder that does not read the hub itself
skill_targets() {
  local cdir
  for cdir in "${CLAUDE_DIRS[@]}"; do printf '%s\n' "${cdir}/skills"; done
  printf '%s\n' "${ANTIGRAVITY}"
}

# dangling: links into this repo or the hub whose target no longer exists (a removed skill)
dangling() {
  local dir entry target cdir
  local dirs=("${HUB}" "${ANTIGRAVITY}")
  for cdir in "${CLAUDE_DIRS[@]}"; do dirs+=("${cdir}/skills" "${cdir}/hooks" "${cdir}/agents"); done
  for dir in "${dirs[@]}"; do
    [ -d "${dir}" ] || continue
    for entry in "${dir}"/*; do
      [ -L "${entry}" ] || continue
      target="$(readlink "${entry}")"
      case "${target}" in
        "${ROOT}"/* | "${HUB}"/*) [ -e "${entry}" ] && continue ;;
        *) continue ;;
      esac
      DRIFT=1
      if [ "${MODE}" = "prune" ]; then
        rm "${entry}"
        say "pruned   ${entry}"
      else
        say "DANGLING ${entry} -> ${target} (run ./install.sh --prune)"
      fi
    done
  done
}

if [ "${MODE}" = "prune" ]; then
  dangling
  python3 -I "${ROOT}/scripts/agents.py" sync >/dev/null
  exit 0
fi

# 0. Links. Git Bash on Windows copies files on `ln -s` unless native links are asked for, and Windows
#    allows those only with Developer Mode or as administrator. Check before any file is moved.
case "$(uname -s)" in
  MINGW* | MSYS*) export MSYS="${MSYS:+${MSYS} }winsymlinks:nativestrict" ;;
esac
can_link() {
  local tmp ok=1
  tmp="$(mktemp -d)" || return 1
  : > "${tmp}/target"
  if ln -s "${tmp}/target" "${tmp}/link" 2>/dev/null && [ -L "${tmp}/link" ]; then ok=0; fi
  rm -rf "${tmp}"
  return "${ok}"
}
if [ "${MODE}" = "apply" ] && ! can_link; then
  printf 'ERROR  cannot create links. Nothing was changed.\n' >&2
  printf '       On Windows, turn on Developer Mode (search "Developer settings" in Start), then run this again.\n' >&2
  exit 1
fi

# 1. Rules
for cdir in "${CLAUDE_DIRS[@]}"; do
  write_file "${cdir}/CLAUDE.md" "@${ROOT}/AGENTS.md"
done
link "${ROOT}/AGENTS.md" "${HOME_DIR}/.codex/AGENTS.md"
link "${ROOT}/AGENTS.md" "${HOME_DIR}/.gemini/GEMINI.md"
link "${ROOT}/AGENTS.md" "${HOME_DIR}/.copilot/copilot-instructions.md"

# 1b. Projects folder: the folder that holds your context-hub clone. Rules and skills read it from this file.
write_file "${HOME_DIR}/.config/context-hub/projects-dir" "${PROJECTS}"

# 2. Our skills: into the hub (Codex, Copilot, Gemini CLI) and every other skills folder
for dir in "${ROOT}"/skills/*/; do
  name="$(basename "${dir}")"
  [ -f "${dir}SKILL.md" ] || continue
  link "${ROOT}/skills/${name}" "${HUB}/${name}"
  while IFS= read -r t; do link "${ROOT}/skills/${name}" "${t}/${name}"; done < <(skill_targets)
done

# 3. Third-party skills that npx skills installed into the hub: link them into every other skills folder
for dir in "${HUB}"/*/; do
  dir="${dir%/}"
  name="$(basename "${dir}")"
  [ -L "${dir}" ] && continue
  [ -f "${dir}/SKILL.md" ] || continue
  while IFS= read -r t; do
    dst="${t}/${name}"
    case "${HARNESS_SPECIFIC}" in
      *" ${name} "*)
        if [ -d "${dst}" ] && [ ! -L "${dst}" ]; then say "own      ${dst} (per-tool build kept)"; continue; fi ;;
    esac
    link "${dir}" "${dst}"
  done < <(skill_targets)
done

# 4. Subagents: Claude reads agents/*.md through links; Codex and Copilot get generated copies
for file in "${ROOT}"/agents/*.md; do
  [ -f "${file}" ] || continue
  for cdir in "${CLAUDE_DIRS[@]}"; do link "${file}" "${cdir}/agents/$(basename "${file}")"; done
done
if [ "${MODE}" = "check" ]; then
  python3 -I "${ROOT}/scripts/agents.py" check || DRIFT=1
else
  if adapter_out="$(python3 -I "${ROOT}/scripts/agents.py" sync 2>&1)"; then
    printf '%s\n' "${adapter_out}" | grep -v '^ok' || true
  else
    printf '%s\n' "${adapter_out}" >&2
    say "FAILED   subagent adapters (see above)"
    DRIFT=1
  fi
fi

# 5. Claude hook
for cdir in "${CLAUDE_DIRS[@]}"; do
  link "${ROOT}/hooks/bash-guard.py" "${cdir}/hooks/bash-guard.py"
done

# 6. settings.json holds account state, so it is checked, never edited (see claude/settings.example.json)
check_settings() {
  local cdir="$1" settings="$1/settings.json"
  if ! command -v jq >/dev/null 2>&1 || [ ! -f "${settings}" ]; then
    DRIFT=1
    say "DRIFT    ${settings} not verified (needs jq and the file)"
    return
  fi
  if jq -e --arg h "${cdir}/hooks/bash-guard.py" \
    '[.hooks.PreToolUse[]? | select((.matcher // "") | test("Bash")) | .hooks[]? | (.command // "")] | any(contains($h))' \
    "${settings}" >/dev/null 2>&1; then
    say "ok       ${settings} registers bash-guard"
  else
    DRIFT=1
    say "DRIFT    ${settings} does not register ${cdir}/hooks/bash-guard.py"
  fi
}
for cdir in "${CLAUDE_DIRS[@]}"; do check_settings "${cdir}"; done

# 6b. The same guard in Codex, Copilot (CLI) and Antigravity (app, CLI and IDE), each told its hook format
#     by one argument. Hook files: Codex ~/.codex/hooks.json, Copilot ~/.copilot/hooks/*.json, Antigravity
#     ~/.gemini/config/hooks.json (each tool's hook docs, checked 2026-11-17). A missing hook file, or a
#     dangling link, is linked to ours. Any other file or link is checked, never replaced, and the entry to
#     add is printed. Antigravity's docs do not say a shell runs the command, so its file is a copy with ~
#     expanded: compared by content, and rewritten only while it holds nothing but our hook.
link "${ROOT}/hooks/bash-guard.py" "${HOME_DIR}/.local/share/context-hub/hooks/bash-guard.py"
expand_home() { sed "s|~/|${HOME_DIR}/|g" "$1"; }
# ours_copy <src> <dst>: dst is missing, dangling, a link to src, or a file holding only our hook
ours_copy() {
  local src="$1" dst="$2"
  [ ! -e "${dst}" ] && return 0
  [ -L "${dst}" ] && [ "$(readlink "${dst}")" = "${src}" ] && return 0
  [ ! -L "${dst}" ] && command -v jq >/dev/null 2>&1 \
    && jq -e 'keys == ["context-hub-guard"]' "${dst}" >/dev/null 2>&1
}
hook_file() {
  local src="$1" dst="$2" tool="$3" how="${4:-link}" want
  if [ "${how}" = "link" ] && [ -L "${dst}" ] && [ "$(readlink "${dst}")" = "${src}" ]; then
    say "ok       ${dst}"
  elif [ "${how}" = "link" ] && [ ! -e "${dst}" ]; then
    link "${src}" "${dst}"
  elif [ "${how}" = "write" ] && [ ! -L "${dst}" ] && [ -f "${dst}" ] \
      && [ "$(cat "${dst}")" = "$(expand_home "${src}")" ]; then
    say "ok       ${dst}"
  elif [ "${how}" = "write" ] && ours_copy "${src}" "${dst}"; then
    DRIFT=1
    if [ "${MODE}" = "check" ]; then
      say "DRIFT    ${dst} missing or differs from the generated copy of ${src}"
      return
    fi
    want="$(expand_home "${src}")"
    mkdir -p "$(dirname "${dst}")"
    if [ -e "${dst}" ] || [ -L "${dst}" ]; then backup "${dst}"; fi
    printf '%s\n' "${want}" > "${dst}"
    say "wrote    ${dst}"
  elif [ "${how}" = "write" ] && ! command -v jq >/dev/null 2>&1; then
    # Without jq a stale copy of ours and a file with other hooks look the same.
    DRIFT=1
    say "DRIFT    ${dst} differs from the generated copy; not verified (needs jq)"
  elif grep -qF "bash-guard.py ${tool}" "${dst}"; then
    say "ok       ${dst} registers bash-guard (${tool})"
  else
    DRIFT=1
    say "DRIFT    ${dst} holds other hooks and does not register bash-guard; add the entry from ${src}"
  fi
}
hook_file "${ROOT}/codex/hooks.json" "${HOME_DIR}/.codex/hooks.json" codex
hook_file "${ROOT}/copilot/context-hub-guard.json" "${HOME_DIR}/.copilot/hooks/context-hub-guard.json" copilot
hook_file "${ROOT}/antigravity/hooks.json" "${HOME_DIR}/.gemini/config/hooks.json" antigravity write

dangling

# 7. Steps Git cannot carry to this machine (private files, installs, settings): see device-todo.md
if [ "${MODE}" = "check" ]; then
  python3 -I "${ROOT}/scripts/device_todo.py" --check || DRIFT=1
else
  python3 -I "${ROOT}/scripts/device_todo.py" || true
fi

# 7b. The one private terms file: created if missing, old aliases.txt and allow.txt merged into it.
#     Also checks that the claude CLI is here, since the push hook's model review needs it.
if [ "${MODE}" = "check" ]; then
  python3 -I "${ROOT}/skills/privacy-scan/scripts/privacy.py" setup --check || DRIFT=1
else
  python3 -I "${ROOT}/skills/privacy-scan/scripts/privacy.py" setup || DRIFT=1
fi

# 8. Shared push hook on your hub and inbox clones (names from ../config). No other repo is touched.
#    The hook is copied out of this repo, because git silently skips a hook file that is missing
#    (for example after checking out an old context-hub commit). A repo's own .githooks/pre-push still
#    runs, after the shared checks.
HOOKS_DIR="${HOME_DIR}/.local/share/context-hub/githooks"
if [ -x "${HOOKS_DIR}/pre-push" ] && cmp -s "${ROOT}/githooks/pre-push" "${HOOKS_DIR}/pre-push"; then
  say "ok       ${HOOKS_DIR}/pre-push"
else
  DRIFT=1
  if [ "${MODE}" = "check" ]; then
    say "DRIFT    ${HOOKS_DIR}/pre-push is missing or differs from githooks/pre-push"
  else
    mkdir -p "${HOOKS_DIR}"
    cp "${ROOT}/githooks/pre-push" "${HOOKS_DIR}/pre-push"
    chmod 755 "${HOOKS_DIR}/pre-push"
    say "wrote    ${HOOKS_DIR}/pre-push"
  fi
fi
# config_value <KEY> <default>: one value from the KEY=value config file, if there is one
config_value() {
  local v=""
  [ -f "${KIT}/config" ] && v="$(grep -E "^$1=" "${KIT}/config" | tail -1 | cut -d= -f2- | tr -d '\r')"
  printf '%s\n' "${v:-$2}"
}
HUB_NAME="$(config_value HUB_REPO hub)"
personal_repos() {
  printf '%s\n' "${HUB_NAME}" "$(config_value INBOX_REPO hub-inbox)"
}
# Compare real paths: on Windows, Git Bash may store /c/Users/... as C:/Users/...
same_dir() { [ -n "$1" ] && [ "$(cd "$1" 2>/dev/null && pwd -P)" = "$(cd "$2" 2>/dev/null && pwd -P)" ]; }
while IFS= read -r repo; do
  dir="${PROJECTS}/${repo}"
  [ -d "${dir}/.git" ] || { say "skip     ${dir} (not cloned here)"; continue; }
  current="$(git -C "${dir}" config --local core.hooksPath || true)"
  if [ -d "${HOOKS_DIR}" ] && same_dir "${current}" "${HOOKS_DIR}"; then
    say "ok       ${dir} uses the shared push hook"
    continue
  fi
  DRIFT=1
  if [ "${MODE}" = "check" ]; then
    say "DRIFT    ${dir} core.hooksPath is '${current}', expected ${HOOKS_DIR}"
  else
    git -C "${dir}" config --local core.hooksPath "${HOOKS_DIR}"
    say "hooked   ${dir}"
  fi
done < <(personal_repos)

# 9. The hub's generated search index branch: laptops never fetch it, so it never fills the clone or
#    shows up as a branch to merge. scripts/hub_fetch_rule.py reads the name from the hub's hub.py.
if [ -d "${PROJECTS}/${HUB_NAME}/.git" ]; then
  if [ "${MODE}" = "check" ]; then rule_mode=check; else rule_mode=apply; fi
  python3 -I "${ROOT}/scripts/hub_fetch_rule.py" "${PROJECTS}/${HUB_NAME}" "${rule_mode}" || DRIFT=1
fi

if [ "${MODE}" = "check" ]; then
  [ "${DRIFT}" = 0 ] && say "clean" || { say "drift found"; exit 1; }
fi
