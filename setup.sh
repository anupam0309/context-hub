#!/usr/bin/env bash
# context-hub setup. Run it from your context-hub clone: Git Bash on Windows, Terminal on macOS or Linux.
# Each command is one step in SETUP.md. Run them in order; each is safe to run again.
#
#   ./setup.sh doctor            check every step, print PASS or FAIL with a fix
#   ./setup.sh init              your config, your private hub and inbox repos, and local clones
#   ./setup.sh supabase [REF]    connect your Supabase project and read its publishable key
#   ./setup.sh tokens            store your two GitHub tokens as the connector's secrets
#   ./setup.sh approve-page      build and publish the approve page
#   ./setup.sh signin            turn on GitHub sign-in and push the sign-in settings
#   ./setup.sh deploy            test and deploy the connector, and keep the project awake
#   ./setup.sh owner USER_ID     lock the connector to your account
#   ./setup.sh agent-kit         install the rules, skills and hooks into your coding tools
#
# Add --dry-run to any command to print what it would change, without changing anything.
# Settings live in ./config (KEY=value). Tokens and secrets never go there.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECTS="$(dirname "${ROOT}")"
CONFIG="${CONTEXT_HUB_CONFIG:-${ROOT}/config}"
CONNECTOR="${ROOT}/connector"
SUPABASE_CLI="supabase@2.122.1"
WRANGLER="wrangler@4.158.0"

DRY=0
ARGS=()
for a in "$@"; do
  case "${a}" in
    --dry-run) DRY=1 ;;
    *) ARGS+=("${a}") ;;
  esac
done
set -- "${ARGS[@]+"${ARGS[@]}"}"

say() { printf '%s\n' "$*"; }
die() { printf 'ERROR  %s\n' "$*" >&2; exit 1; }
# run: change something. In a dry run, only print it.
run() {
  if [ "${DRY}" = 1 ]; then say "would run: $*"; else "$@"; fi
}

# Python: python3, else python (Windows often has only python).
PY=""
for c in python3 python; do
  if command -v "${c}" >/dev/null 2>&1 && "${c}" -c 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then
    PY="${c}"
    break
  fi
done

cfg_get() {
  [ -f "${CONFIG}" ] || { printf '\n'; return; }
  grep -E "^$1=" "${CONFIG}" | tail -1 | cut -d= -f2- | tr -d '\r'
}

# cfg_set KEY VALUE: replace or add one line in the config file.
cfg_set() {
  if [ "${DRY}" = 1 ]; then say "would set ${1} in ${CONFIG}"; return; fi
  "${PY}" -I - "${CONFIG}" "$1" "$2" <<'EOF'
import sys
path, key, value = sys.argv[1:4]
with open(path, encoding="utf-8") as f:
    lines = f.read().splitlines()
for i, line in enumerate(lines):
    if line.startswith(key + "="):
        lines[i] = f"{key}={value}"
        break
else:
    lines.append(f"{key}={value}")
with open(path, "w", encoding="utf-8", newline="\n") as f:
    f.write("\n".join(lines) + "\n")
EOF
}

need() {
  local c
  for c in "$@"; do command -v "${c}" >/dev/null 2>&1 || die "${c} is not installed. See docs/prerequisites.md."; done
  [ -n "${PY}" ] || die "Python 3.9 or newer is not on PATH (python3 or python). See docs/prerequisites.md."
}

owner() { cfg_get GITHUB_OWNER; }
ref() { cfg_get SUPABASE_PROJECT_REF; }
supabase_url() { printf 'https://%s.supabase.co\n' "$(ref)"; }
sb() { run npx --yes "${SUPABASE_CLI}" "$@"; }

require_config() {
  [ -f "${CONFIG}" ] || die "No config yet. Run ./setup.sh init first."
  local k
  for k in "$@"; do [ -n "$(cfg_get "${k}")" ] || die "${k} is empty in ${CONFIG}. Run the step that sets it (see SETUP.md)."; done
}

# secret_file NAME=VALUE...: a private temp file for `supabase secrets set --env-file`, removed on exit.
SECRET_TMP=""
cleanup() { [ -n "${SECRET_TMP}" ] && [ -f "${SECRET_TMP}" ] && rm -f "${SECRET_TMP}"; return 0; }
trap cleanup EXIT
set_secrets() {
  local line
  SECRET_TMP="$(mktemp)"
  chmod 600 "${SECRET_TMP}"
  for line in "$@"; do printf '%s\n' "${line}" >> "${SECRET_TMP}"; done
  sb secrets set --env-file "${SECRET_TMP}" --project-ref "$(ref)"
  rm -f "${SECRET_TMP}"
  SECRET_TMP=""
}

read_secret() {  # read_secret PROMPT: read without echo, print the value
  local v
  printf '%s' "$1" >&2
  IFS= read -rs v
  printf '\n' >&2
  printf '%s' "${v}"
}

settings() {  # write the connector's settings.ts and config.toml from the config
  (cd "${CONNECTOR}" && CONTEXT_HUB_CONFIG="${CONFIG}" node scripts/settings.mjs)
}

# ---------------------------------------------------------------- step 3: init
make_repo() {  # make_repo NAME TEMPLATE_DIR DESCRIPTION
  local name="$1" template="$2" desc="$3" slug tmp
  slug="$(owner)/${name}"
  if gh repo view "${slug}" >/dev/null 2>&1; then
    say "ok       ${slug} exists"
  else
    run gh repo create "${slug}" --private --description "${desc}"
    if [ "${DRY}" = 1 ]; then
      say "would push the contents of ${template} to ${slug} as its first commit"
    else
      tmp="$(mktemp -d)"
      cp -R "${template}/." "${tmp}/"
      git -C "${tmp}" init -q -b main
      git -C "${tmp}" add -A
      git -C "${tmp}" commit -q -m "chore: start from the context-hub template"
      git -C "${tmp}" push -q "https://github.com/${slug}.git" main
      rm -rf "${tmp}"
      say "created  ${slug} (private)"
    fi
  fi
  if [ -d "${PROJECTS}/${name}/.git" ]; then
    say "ok       ${PROJECTS}/${name} is cloned"
  else
    run gh repo clone "${slug}" "${PROJECTS}/${name}"
  fi
}

cmd_init() {
  need git gh node npm
  gh auth status >/dev/null 2>&1 || die "gh is not signed in. Run: gh auth login"
  # Checked before anything is created: a commit that fails later would leave an empty hub behind.
  # Asked from /, so a name set only in this clone does not count.
  if [ "${DRY}" = 0 ] && ! { git -C / var GIT_AUTHOR_IDENT && git -C / var GIT_COMMITTER_IDENT; } >/dev/null 2>&1; then
    die "Git does not know your name and email yet. Nothing was changed. Set them, then run this again:
  git config --global user.name \"Your Name\"
  git config --global user.email \"$(gh api user --jq .id)+$(gh api user --jq .login)@users.noreply.github.com\""
  fi
  if [ ! -f "${CONFIG}" ]; then
    run cp "${ROOT}/config.example" "${CONFIG}"
  fi
  if [ -z "$(owner)" ]; then
    cfg_set GITHUB_OWNER "$(gh api user --jq .login)"
  fi
  if [ -z "$(cfg_get COMMITTER_EMAIL)" ] && [ "${DRY}" = 0 ]; then
    cfg_set COMMITTER_EMAIL "$(gh api user --jq .id)+$(gh api user --jq .login)@users.noreply.github.com"
  fi
  run gh auth setup-git
  make_repo "$(cfg_get HUB_REPO)" "${ROOT}/hub-template" "My hub: shared memory for my AI tools"
  make_repo "$(cfg_get INBOX_REPO)" "${ROOT}/inbox-template" "Notes my chat apps save, waiting to be filed into my hub"
  say ""
  say "Next: SETUP.md step 4. Your time zone is $(cfg_get TIME_ZONE); change TIME_ZONE in config if you like."
}

# ---------------------------------------------------------------- step 4: supabase
cmd_supabase() {
  need node npm
  require_config GITHUB_OWNER
  local r="${1:-$(ref)}" keys key
  if [ -z "${r}" ]; then
    printf 'Paste your Supabase project ref (the 20 letters in https://<ref>.supabase.co): ' >&2
    IFS= read -r r
  fi
  printf '%s' "${r}" | grep -Eq '^[a-z0-9]{20}$' || die "That does not look like a project ref (20 lowercase letters and digits)."
  cfg_set SUPABASE_PROJECT_REF "${r}"
  if [ "${DRY}" = 1 ]; then
    say "would sign in to the Supabase CLI if needed, and read the publishable key of ${r}"
    return
  fi
  npx --yes "${SUPABASE_CLI}" projects list >/dev/null 2>&1 || npx --yes "${SUPABASE_CLI}" login
  keys="$(npx --yes "${SUPABASE_CLI}" projects api-keys --project-ref "${r}" -o json 2>/dev/null || true)"
  key="$(printf '%s' "${keys}" | "${PY}" -I -c '
import json, sys
try:
    items = json.load(sys.stdin)
except ValueError:
    items = []
for item in items if isinstance(items, list) else []:
    words = " ".join(str(item.get(k, "")) for k in ("name", "type", "id")).lower()
    if "publishable" in words and item.get("api_key"):
        print(item["api_key"])
        break
')"
  if [ -z "${key}" ]; then
    say "Could not read the publishable key. In Supabase: Project Settings, API Keys, copy the Publishable key."
    printf 'Paste it here: ' >&2
    IFS= read -r key
  fi
  case "${key}" in sb_publishable_*) ;; *) die "A publishable key starts with sb_publishable_." ;; esac
  cfg_set SUPABASE_PUBLISHABLE_KEY "${key}"
  settings
  say "ok       Supabase project ${r} connected. Next: SETUP.md step 5."
}

# ---------------------------------------------------------------- step 5: tokens
check_token() {  # check_token TOKEN REPO EXPECT_STATUS LABEL
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $1" "https://api.github.com/repos/$(owner)/$2")"
  [ "${code}" = "$3" ] || die "$4: GitHub answered ${code} for $(owner)/$2, expected $3. Check the token's repository access (SETUP.md step 5)."
}

cmd_tokens() {
  need curl
  require_config GITHUB_OWNER SUPABASE_PROJECT_REF
  local hub inbox read_tok inbox_tok
  hub="$(cfg_get HUB_REPO)"
  inbox="$(cfg_get INBOX_REPO)"
  if [ "${DRY}" = 1 ]; then
    say "would ask for two tokens, check each reaches only its repo, then store HUB_READ_TOKEN and INBOX_TOKEN as function secrets"
    return
  fi
  read_tok="$(read_secret "Token 1, read-only access to ${hub}: ")"
  inbox_tok="$(read_secret "Token 2, read and write access to ${inbox}: ")"
  check_token "${read_tok}" "${hub}" 200 "Token 1"
  check_token "${read_tok}" "${inbox}" 404 "Token 1 (it must not reach the inbox)"
  check_token "${inbox_tok}" "${inbox}" 200 "Token 2"
  check_token "${inbox_tok}" "${hub}" 404 "Token 2 (it must not reach the hub)"
  set_secrets "HUB_READ_TOKEN=${read_tok}" "INBOX_TOKEN=${inbox_tok}"
  say "ok       both tokens stored as secrets. Next: SETUP.md step 6."
}

# ---------------------------------------------------------------- step 6: approve page
publish_github_pages() {
  local slug tmp
  slug="$(owner)/$(cfg_get APPROVE_REPO)"
  if ! gh repo view "${slug}" >/dev/null 2>&1; then
    run gh repo create "${slug}" --public --description "The approve page for my context-hub connector"
  fi
  if [ "${DRY}" = 1 ]; then
    say "would copy connector/consent/dist into ${slug} and push it"
  else
    tmp="$(mktemp -d)"
    git -C "${tmp}" init -q -b main
    cp -R "${CONNECTOR}/consent/dist/." "${tmp}/"
    git -C "${tmp}" add -A
    git -C "${tmp}" commit -q -m "chore: publish the approve page"
    # The repo holds only this generated page, so each publish replaces it.
    git -C "${tmp}" push -q --force "https://github.com/${slug}.git" main
    rm -rf "${tmp}"
  fi
  if gh api "repos/${slug}/pages" >/dev/null 2>&1; then
    say "ok       GitHub Pages is on for ${slug}"
  else
    run gh api -X POST "repos/${slug}/pages" -f "source[branch]=main" -f "source[path]=/"
  fi
}

cmd_approve_page() {
  need node npm git
  require_config GITHUB_OWNER SUPABASE_PROJECT_REF SUPABASE_PUBLISHABLE_KEY
  local host url
  host="$(cfg_get APPROVE_HOST)"
  case "${host}" in
    github-pages) url="https://$(owner | tr '[:upper:]' '[:lower:]').github.io/$(cfg_get APPROVE_REPO)" ;;
    cloudflare-pages)
      [ -n "$(cfg_get CLOUDFLARE_PROJECT)" ] || die "Set CLOUDFLARE_PROJECT in config for cloudflare-pages."
      url="https://$(cfg_get CLOUDFLARE_PROJECT).pages.dev" ;;
    *) die "APPROVE_HOST must be github-pages or cloudflare-pages." ;;
  esac
  cfg_set APPROVE_URL "${url}"
  if [ "${DRY}" = 1 ]; then
    say "would build the approve page for ${host}"
  else
    (cd "${CONNECTOR}" && npm ci --silent && CONTEXT_HUB_CONFIG="${CONFIG}" node consent/build.mjs)
  fi
  if [ "${host}" = github-pages ]; then
    publish_github_pages
  else
    run npx --yes "${WRANGLER}" pages project create "$(cfg_get CLOUDFLARE_PROJECT)" --production-branch main || true
    run npx --yes "${WRANGLER}" pages deploy "${CONNECTOR}/consent/dist" --project-name "$(cfg_get CLOUDFLARE_PROJECT)" --branch main
  fi
  say "ok       approve page: ${url}/consent (GitHub Pages can take a minute or two to go live). Next: SETUP.md step 7."
}

# ---------------------------------------------------------------- step 7: sign-in
cmd_signin() {
  need node npm
  require_config SUPABASE_PROJECT_REF APPROVE_URL
  say "Create a GitHub OAuth app (SETUP.md step 7) with:"
  say "  Homepage URL:               $(cfg_get APPROVE_URL)"
  say "  Authorization callback URL: $(supabase_url)/auth/v1/callback"
  if [ "${DRY}" = 1 ]; then
    say "would ask for the app's client ID and secret, then push the sign-in settings with sign-ups on"
    return
  fi
  local id secret
  printf 'Client ID: ' >&2
  IFS= read -r id
  secret="$(read_secret "Client secret: ")"
  [ -n "${id}" ] && [ -n "${secret}" ] || die "Both the client ID and the secret are needed."
  # Sign-ups stay on only until you have signed in once (step 9).
  (cd "${CONNECTOR}" && SIGNUP=true REGISTRATION=false CONTEXT_HUB_CONFIG="${CONFIG}" node scripts/settings.mjs >/dev/null)
  # Run from the connector folder: the CLI reads supabase/config.toml from where it runs.
  (cd "${CONNECTOR}" && SUPABASE_AUTH_EXTERNAL_GITHUB_CLIENT_ID="${id}" SUPABASE_AUTH_EXTERNAL_GITHUB_SECRET="${secret}" \
    npx --yes "${SUPABASE_CLI}" config push --project-ref "$(ref)" --yes)
  settings >/dev/null
  say "ok       GitHub sign-in is on. Next: SETUP.md step 8."
}

# ---------------------------------------------------------------- step 8: deploy
cmd_deploy() {
  need node npm gh
  require_config GITHUB_OWNER SUPABASE_PROJECT_REF SUPABASE_PUBLISHABLE_KEY
  if [ "${DRY}" = 1 ]; then
    say "would run the connector's tests (npm ci, npm run check)"
  else
    (cd "${CONNECTOR}" && npm ci --silent && CONTEXT_HUB_CONFIG="${CONFIG}" npm run check --silent)
  fi
  sb functions deploy hub --no-verify-jwt --use-api --project-ref "$(ref)" --workdir "${CONNECTOR}"
  local repo
  repo="$(owner)/$(cfg_get HUB_REPO)"
  run gh variable set SUPABASE_URL --body "$(supabase_url)" --repo "${repo}"
  run gh variable set SUPABASE_PUBLISHABLE_KEY --body "$(cfg_get SUPABASE_PUBLISHABLE_KEY)" --repo "${repo}"
  say "ok       connector deployed: $(supabase_url)/functions/v1/hub/mcp. Next: SETUP.md step 9."
}

# ---------------------------------------------------------------- step 9: owner
cmd_owner() {
  require_config SUPABASE_PROJECT_REF
  local id="${1:-}"
  [ -n "${id}" ] || die "Usage: ./setup.sh owner USER_ID (open $(cfg_get APPROVE_URL)/consent, sign in, copy the id)."
  printf '%s' "${id}" | grep -Eiq '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' || die "A user id looks like 1b2c3d4e-...: 36 characters."
  set_secrets "OWNER_USER_ID=${id}"
  say "ok       the connector now answers only to you."
  say "Now turn sign-ups off: Supabase, Authentication, Sign In / Providers, turn off \"Allow new users to sign up\", Save."
  say "Next: SETUP.md step 10."
}

# ---------------------------------------------------------------- step 11: agent kit
cmd_agent_kit() {
  need git
  say "What install.sh would change (it backs up any file it replaces):"
  bash "${ROOT}/agent-kit/install.sh" --check || true
  if [ "${DRY}" = 1 ]; then return; fi
  printf 'Apply these changes? [y/N] ' >&2
  local answer
  IFS= read -r answer
  case "${answer}" in
    y | Y | yes) bash "${ROOT}/agent-kit/install.sh" ;;
    *) say "Nothing changed." ;;
  esac
}

# ---------------------------------------------------------------- doctor
FAILS=0
pass() { say "PASS     step $1: $2"; }
fail() { say "FAIL     step $1: $2"; say "         fix: $3"; FAILS=$((FAILS + 1)); }
skip() { say "SKIP     step $1: $2"; }

http_code() { curl -s -o /dev/null -w '%{http_code}' "$@" 2>/dev/null || printf '000'; }

cmd_doctor() {
  local c v o r hub inbox url code
  for c in git gh node npm curl; do
    if command -v "${c}" >/dev/null 2>&1; then pass 1 "${c} is installed"; else fail 1 "${c} is missing" "install it (docs/prerequisites.md)"; fi
  done
  if [ -n "${PY}" ]; then pass 1 "Python 3.9+ is installed (${PY})"; else fail 1 "Python 3.9+ is missing" "install Python 3 and make python3 or python work in this shell"; fi
  if command -v node >/dev/null 2>&1; then
    v="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || printf 0)"
    if [ "${v}" -ge 20 ] 2>/dev/null; then pass 1 "Node.js ${v} (20 or newer)"; else fail 1 "Node.js ${v} is too old" "install Node.js 20 or newer"; fi
  fi
  for c in gitleaks claude; do
    command -v "${c}" >/dev/null 2>&1 && pass 1 "${c} is installed (used by the push hook)" \
      || fail 1 "${c} is missing (the push hook needs it)" "install it (docs/prerequisites.md)"
  done
  if gh auth status >/dev/null 2>&1; then pass 2 "gh is signed in"; else fail 2 "gh is not signed in" "run: gh auth login"; fi

  if [ ! -f "${CONFIG}" ]; then
    fail 3 "no config file" "run: ./setup.sh init"
    say ""; say "${FAILS} problem(s). Fix the first FAIL, then run ./setup.sh doctor again."; exit 1
  fi
  o="$(owner)"; hub="$(cfg_get HUB_REPO)"; inbox="$(cfg_get INBOX_REPO)"
  for r in "${hub}" "${inbox}"; do
    v="$(gh repo view "${o}/${r}" --json visibility --jq .visibility 2>/dev/null || true)"
    case "${v}" in
      PRIVATE) pass 3 "${o}/${r} exists and is private" ;;
      "") fail 3 "${o}/${r} not found" "run: ./setup.sh init" ;;
      *) fail 3 "${o}/${r} is ${v}" "make it private: gh repo edit ${o}/${r} --visibility private --accept-visibility-change-consequences" ;;
    esac
    if [ -d "${PROJECTS}/${r}/.git" ]; then pass 3 "${r} is cloned next to context-hub"; else fail 3 "${r} is not cloned at ${PROJECTS}/${r}" "run: ./setup.sh init"; fi
  done

  if [ -z "$(ref)" ] || [ -z "$(cfg_get SUPABASE_PUBLISHABLE_KEY)" ]; then
    fail 4 "Supabase project not set in config" "run: ./setup.sh supabase"
  else
    code="$(http_code -H "apikey: $(cfg_get SUPABASE_PUBLISHABLE_KEY)" "$(supabase_url)/auth/v1/health")"
    if [ "${code}" = 200 ]; then pass 4 "Supabase project $(ref) answers"; else fail 4 "Supabase answered ${code}" "check the ref and key; a paused project is restored from its dashboard"; fi
  fi

  if npx --yes "${SUPABASE_CLI}" secrets list --project-ref "$(ref)" > "${TMPDIR:-/tmp}/context-hub-secrets.$$" 2>/dev/null; then
    for c in HUB_READ_TOKEN INBOX_TOKEN; do
      if grep -q "${c}" "${TMPDIR:-/tmp}/context-hub-secrets.$$"; then pass 5 "secret ${c} is set"; else fail 5 "secret ${c} is missing" "run: ./setup.sh tokens"; fi
    done
    if grep -q OWNER_USER_ID "${TMPDIR:-/tmp}/context-hub-secrets.$$"; then pass 9 "secret OWNER_USER_ID is set"; else fail 9 "secret OWNER_USER_ID is missing" "SETUP.md step 9"; fi
  else
    skip 5 "could not list secrets (sign in with: npx ${SUPABASE_CLI} login)"
  fi
  rm -f "${TMPDIR:-/tmp}/context-hub-secrets.$$"

  url="$(cfg_get APPROVE_URL)"
  if [ -z "${url}" ]; then
    fail 6 "no approve page yet" "run: ./setup.sh approve-page"
  else
    code="$(http_code -L "${url}/consent")"
    if [ "${code}" = 200 ]; then pass 6 "approve page is live at ${url}/consent"; else fail 6 "approve page answered ${code}" "run: ./setup.sh approve-page, then wait a minute for GitHub Pages"; fi
  fi

  code="$(http_code "$(supabase_url)/functions/v1/hub/.well-known/oauth-protected-resource")"
  if [ "${code}" = 200 ]; then pass 8 "connector is deployed"; else fail 8 "connector answered ${code}" "run: ./setup.sh deploy"; fi
  code="$(http_code -X POST -H 'Content-Type: application/json' -d '{}' "$(supabase_url)/functions/v1/hub/mcp")"
  if [ "${code}" = 401 ]; then pass 8 "connector refuses calls without sign-in (401)"; else fail 8 "a call without sign-in got ${code}, expected 401" "run: ./setup.sh deploy"; fi

  if bash "${ROOT}/agent-kit/install.sh" --check >/dev/null 2>&1; then pass 11 "agent kit is installed"; else fail 11 "agent kit is not installed or has drift" "run: ./setup.sh agent-kit"; fi

  say ""
  if [ "${FAILS}" = 0 ]; then
    say "All checks pass. Last test (step 12): ask a connected chat app to \"search my hub for welcome\"."
  else
    say "${FAILS} problem(s). Fix the first FAIL, then run ./setup.sh doctor again."
    exit 1
  fi
}

case "${1:-}" in
  doctor) cmd_doctor ;;
  init) cmd_init ;;
  supabase) shift; cmd_supabase "$@" ;;
  tokens) cmd_tokens ;;
  approve-page) cmd_approve_page ;;
  signin) cmd_signin ;;
  deploy) cmd_deploy ;;
  owner) shift; cmd_owner "$@" ;;
  agent-kit) cmd_agent_kit ;;
  "" | -h | --help | help) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//' ;;
  *) die "Unknown command: $1. Run ./setup.sh help." ;;
esac
