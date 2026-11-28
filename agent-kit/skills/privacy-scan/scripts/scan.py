#!/usr/bin/env python3
"""Scan what a push or publish would expose for client, org and person identifiers and secrets.

Standard library only. Read-only: never writes to a repository. JSON on stdout with --json,
otherwise a short report. A matched private term is never printed: findings name the term by its
index in the merged term list, so the output is safe to paste into a chat, a PR or a log.

A leak is a value reaching people who did not already have it. So when every push URL of a repository
is confirmed private and has the base, a value already there is not reported, and a note lists what
was skipped. A client's own repository therefore pushes its own name freely, while another client's
name or a new person's email still stops the push. Secret findings are never skipped. --strict turns
this off.

Exit codes: 0 clean, 1 findings, 2 usage or environment error.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path

EXIT_CLEAN, EXIT_FINDINGS, EXIT_ERROR = 0, 1, 2

REMOTE_TIMEOUT = 5  # seconds for the anonymous visibility check
LS_REMOTE_TIMEOUT = 20  # seconds to read a remote's branches
PRIVATE_CHECK_HOSTS = {"github.com"}  # hosts where a 404 to an anonymous request is known to mean private

# The one private decisions file, kept outside every repository. One line per term:
#   <term>                      flagged; replace it with a neutral form
#   <term> = <CodeName>         flagged; replace it with this code name, the same on every device
#   <term> = allow              never flagged; recorded so the reviewer does not ask again
#   <term> = allow:<owner/repo> flagged, except on that repository's confirmed private remote
USER_TERMS = Path(os.environ.get("PRIVACY_SCAN_TERMS", Path.home() / ".config/privacy-scan/terms.txt"))
# Files the one terms file replaced. While one exists, the scan stops, so no device loses its code names.
LEGACY_FILES = ("aliases.txt", "allow.txt")
TERM_CODES: dict[int, str] = {}  # term index -> code name, filled by main()
REPO_ALLOWS: dict[str, set[str]] = {}  # lowercased term -> owner/repo keys that own it, filled by main()
REPO_DENYLIST = ".identifier-denylist"
SHORT_TERM = 5  # terms this short (letters and digits only) must match as whole words
MAX_FILE_BYTES = 2 * 1024 * 1024
TEXT_SNIFF = 8192

# Values that look like identifiers but are safe in public docs and fixtures.
SAFE_EMAIL = re.compile(
    r"@(?:[\w.-]+\.)?(?:example\.(?:com|org|net)|[\w-]+\.invalid|users\.noreply\.github\.com|noreply\.[\w.-]+)$"
    r"|^(?:noreply|no-reply|git|security|support)@",
    re.IGNORECASE,
)
SAFE_HOST_PART = re.compile(r"^(?:my-?domain|mydomainname|example|sample|test|\{domain\}|<[^>]+>|\*)$", re.IGNORECASE)

PATTERNS: dict[str, re.Pattern[str]] = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    # Tenant-specific hosts: Salesforce My Domain, CloudHub app URLs, Workday tenants.
    "tenant-host": re.compile(
        r"\b([A-Za-z0-9{}<>*-]+)\.(?:(?:sandbox|develop|scratch)\.)?my\.salesforce\.com\b"
        r"|\b([a-z0-9-]+-[a-z0-9]{6})\.[a-z0-9]{6}-\d\.[a-z]{3}-[a-z]\d\.cloudhub\.io\b"
        r"|\b([a-z0-9-]+)\.workday\.com\b",
        re.IGNORECASE,
    ),
    # Salesforce org IDs (00D...) in 15 or 18 character form.
    "salesforce-org-id": re.compile(r"\b00D[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?\b"),
    # A real user's home directory leaks a person's name and a machine layout.
    "home-path": re.compile(r"(?:/Users|/home)/(?!runner\b|user\b|me\b|example\b|<)[A-Za-z0-9._-]+/"),
    # A whole IPv4 address (four parts), so a three-part version such as ^10.6.0 is not one.
    "private-ip": re.compile(r"\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})\b"),
}


@dataclass
class Finding:
    repo: str
    source: str  # diff, untracked, commit, path
    location: str  # file:line, or commit sha
    category: str  # term, email, tenant-host, ...
    detail: str  # masked value or "term #N"; never a raw private term


@dataclass
class RepoResult:
    repo: str
    base: str | None
    scanned: dict[str, int] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def run(args: list[str], cwd: Path, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    """Run a command and decode its output without newline translation, so a lone CR stays inside its line."""
    proc = subprocess.run(args, cwd=cwd, input=stdin.encode() if stdin is not None else None,
                          capture_output=True, check=False)
    return subprocess.CompletedProcess(args, proc.returncode, proc.stdout.decode("utf-8", "replace"),
                                       proc.stderr.decode("utf-8", "replace"))


def mask(value: str) -> str:
    """Keep enough shape to locate a value without repeating it."""
    if "@" in value:
        user, _, domain = value.partition("@")
        tld = domain.rsplit(".", 1)[-1]
        return f"{user[:1]}***@{domain[:1]}***.{tld}"
    return value[:2] + "***" + (value[-3:] if len(value) > 8 else "")


# ---------------------------------------------------------------------------------------------
# Terms


# A code name is one capitalized word, so a bare term such as "tenant = acme" is never read as one.
CODE_NAME = re.compile(r"[A-Z][A-Za-z0-9-]*")


def valid_code_name(word: str) -> bool:
    """One capitalized word that does not read back as `allow`."""
    return bool(CODE_NAME.fullmatch(word)) and word.lower() != "allow"


@dataclass
class TermEntry:
    """Every decision the terms file holds for one term (matched case-insensitively)."""
    term: str
    code: str | None = None
    bare: bool = False  # a line with no decision: flag it, replace with a neutral form
    allow: bool = False  # never flagged
    repos: set[str] = field(default_factory=set)  # owner/repo keys whose private remote owns it
    lines: list[int] = field(default_factory=list)

    @property
    def flagged(self) -> bool:
        # Allowed and also bare or code-named is a conflict: flag it, which is the safe side.
        return not self.allow or self.bare or self.code is not None


def parse_decision(line: str) -> tuple[str, str]:
    """Split one terms-file line into (term, decision). The decision is "" for a bare term.

    The separator is " = " with spaces, so a term holding a plain "=" stays whole. The right side
    counts only when it is `allow`, `allow:<owner/repo>` or one capitalized code-name word.
    """
    term, sep, right = line.rpartition(" = ")
    right = right.strip()
    if sep and term.strip():
        if right.lower() == "allow" or (right.lower().startswith("allow:") and len(right) > 6) \
                or CODE_NAME.fullmatch(right):
            return term.strip(), right
    return line, ""


def read_terms_file(path: Path) -> dict[str, TermEntry]:
    """The decisions in a terms file, keyed by lowercased term. Missing file: no decisions."""
    entries: dict[str, TermEntry] = {}
    if not path.is_file():
        return entries
    for number, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        term, decision = parse_decision(line)
        entry = entries.setdefault(term.lower(), TermEntry(term))
        entry.lines.append(number)
        if decision.lower() == "allow":
            entry.allow = True
        elif decision.lower().startswith("allow:"):
            entry.repos.add(remote_key(decision[6:].strip()))
        elif decision:
            entry.code = decision
        else:
            entry.bare = True
    return entries


def term_conflicts(entries: dict[str, TermEntry]) -> list[str]:
    """Line numbers (never terms) of entries that allow a term and also flag it."""
    return [f"lines {', '.join(map(str, e.lines))}" for e in entries.values() if e.allow and (e.code or e.bare)]


def legacy_files() -> list[Path]:
    return [USER_TERMS.parent / name for name in LEGACY_FILES if (USER_TERMS.parent / name).exists()]


def load_terms(files: list[Path], inline: list[str], repo_roots: list[Path]) -> list[str]:
    """Every flagged term: the user's terms file, then task files, repo denylists and --term values.

    Fills TERM_CODES and REPO_ALLOWS from the user's terms file. Only that file holds decisions; a term
    a task file or denylist names is flagged even if the user's file allows it.
    """
    entries = read_terms_file(USER_TERMS)
    terms = [e.term for e in entries.values() if e.flagged]
    for path in [*files, *(root / REPO_DENYLIST for root in repo_roots)]:
        if path.is_file():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    terms.append(line)
    terms.extend(t.strip() for t in inline if t.strip())
    unique: dict[str, str] = {}
    for term in terms:
        unique.setdefault(term.lower(), term)
    merged = list(unique.values())
    TERM_CODES.clear()
    REPO_ALLOWS.clear()
    for index, term in enumerate(merged, start=1):
        entry = entries.get(term.lower())
        if entry and entry.code:
            TERM_CODES[index] = entry.code
        if entry and entry.repos:
            REPO_ALLOWS[term.lower()] = set(entry.repos)
    return merged


def remote_key(url: str) -> str:
    """The owner/repo path of a remote URL (lowercased), or the value itself when it has no such shape."""
    match = REMOTE_URL.fullmatch(url)
    if match:
        return match["path"].lower()
    return url.lower() if re.fullmatch(r"[\w.-]+/[\w.-]+", url) else url


def allowed_terms(urls: list[str]) -> set[str]:
    """Terms (lowercased) the terms file lets every one of these push URLs own."""
    if not urls:
        return set()
    keys = {remote_key(url) for url in urls}
    return {term for term, repos in REPO_ALLOWS.items() if keys <= repos}


def compile_terms(terms: list[str]) -> list[re.Pattern[str]]:
    compiled = []
    for term in terms:
        body = re.escape(term)
        if len(term) <= SHORT_TERM and term.isalnum():
            body = rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])"
        compiled.append(re.compile(body, re.IGNORECASE))
    return compiled


# ---------------------------------------------------------------------------------------------
# Matching


def scan_text(text: str, terms: list[re.Pattern[str]], allow_emails: set[str],
              holdings: RemoteHoldings | None = None) -> list[tuple[str, str]]:
    hits: list[tuple[str, str]] = []
    for index, pattern in enumerate(terms, start=1):
        if pattern.search(text) and not (holdings and holdings.holds_term(index)):
            code = TERM_CODES.get(index)
            hits.append(("term", f"term #{index}" + (f", code name: {code}" if code else "")))
    for category, pattern in PATTERNS.items():
        for match in pattern.finditer(text):
            value = match.group(0)
            if category == "email" and (SAFE_EMAIL.search(value) or value.lower() in allow_emails):
                continue
            if category == "tenant-host":
                label = next((g for g in match.groups() if g), "").strip("<>{}*")
                if not label or SAFE_HOST_PART.match(label):
                    continue
            if holdings and holdings.holds_value(category, value):
                continue
            hits.append((category, mask(value)))
    return hits


def is_text(path: Path) -> bool:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return False
        with path.open("rb") as handle:
            return b"\0" not in handle.read(TEXT_SNIFF)
    except OSError:
        return False


# ---------------------------------------------------------------------------------------------
# Git scope


def repo_root(path: Path) -> Path | None:
    result = run(["git", "rev-parse", "--show-toplevel"], path)
    return Path(result.stdout.strip()) if result.returncode == 0 else None


def resolve_base(root: Path, explicit: str | None) -> str | None:
    """What the remote already has: explicit ref, upstream, origin/HEAD, then origin/main or master."""
    candidates = [explicit] if explicit else []
    upstream = run(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], root)
    if upstream.returncode == 0:
        candidates.append(upstream.stdout.strip())
    head = run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], root)
    if head.returncode == 0:
        candidates.append(head.stdout.strip())
    candidates += ["origin/main", "origin/master"]
    for ref in candidates:
        if ref and run(["git", "rev-parse", "--verify", "--quiet", ref], root).returncode == 0:
            merge = run(["git", "merge-base", "HEAD", ref], root)
            return merge.stdout.strip() if merge.returncode == 0 else ref
    return None


HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


# Fixed prefixes and unquoted paths, whatever the user's diff config says, so the parser sees one format.
GIT_PLAIN = ["git", "-c", "core.quotePath=false"]
DIFF_OPTS = ["--no-color", "--no-ext-diff", "-U0", "--diff-filter=ACMRT", "--src-prefix=a/", "--dst-prefix=b/"]


def parse_added(text: str) -> list[tuple[str, str, int, str]]:
    """(commit, file, line, text) for every added line in `git diff` or `git log -p` output.

    A `+++` line is a file header only outside a hunk, so an added line that starts with `++` stays
    content. Splits on newlines only, so a form feed or other separator inside a line keeps its text.
    """
    lines: list[tuple[str, str, int, str]] = []
    sha, current, number, in_hunk = "", "", 0, False
    for raw in text.split("\n"):
        if raw.startswith("\0"):
            sha, current, in_hunk = raw[1:11], "", False
        elif raw.startswith("diff "):
            current, in_hunk = "", False
        elif not in_hunk and raw.startswith("+++ "):
            name = raw[4:].rstrip("\t").strip('"')  # git ends a name holding a space with a tab
            current = "" if name == "/dev/null" else name[2:] if name.startswith("b/") else name
        elif raw.startswith("@@"):
            match = HUNK.match(raw)
            number, in_hunk = (int(match.group(1)) if match else 0), True
        elif in_hunk and raw.startswith("+") and current:
            lines.append((sha, current, number, raw[1:]))
            number += 1
    return lines


def added_lines(root: Path, base: str | None) -> list[tuple[str, int, str]]:
    """Lines added between the base and the working tree (committed, staged and unstaged)."""
    args = [*GIT_PLAIN, "diff", *DIFF_OPTS]
    args += [base] if base else ["--cached", "4b825dc642cb6eb9a060e54bf8d69288fbee4904"]
    return [(file, number, text) for _, file, number, text in parse_added(run(args, root).stdout)]


def range_added_lines(root: Path, rev: list[str]) -> list[tuple[str, str]]:
    """Lines each commit in a range added, as (location, text). A later commit cannot hide them.

    A merge shows only what its author changed beyond an automatic re-merge (`remerge`), so a term
    added while resolving a conflict is seen, but what a pull brought in from the remote is not
    reported again.
    """
    proc = run([*GIT_PLAIN, "log", "-p", *DIFF_OPTS, "--diff-merges=remerge", "--format=%x00%H", *rev], root)
    if proc.returncode != 0:
        raise ValueError(f"cannot read the commit range {' '.join(rev)}")
    return [(f"{file}:{number} @{sha}", text) for sha, file, number, text in parse_added(proc.stdout)]


def range_added_paths(root: Path, rev: list[str]) -> list[tuple[str, str]]:
    """File names each commit in a range added or renamed to, as (location, name). A name reaches the remote too."""
    proc = run([*GIT_PLAIN, "log", "--name-only", "--diff-filter=ACR", "--diff-merges=remerge",
                "--format=%x00%H", *rev], root)
    if proc.returncode != 0:
        raise ValueError(f"cannot read the commit range {' '.join(rev)}")
    names, sha = [], ""
    for line in proc.stdout.split("\n"):
        if line.startswith("\0"):
            sha = line[1:11]
        elif line:
            names.append((f"{line} (file name) @{sha}", line))
    return names


def tree_added_paths(root: Path, base: str | None) -> list[str]:
    """File names added or renamed to between the base and the working tree."""
    args = [*GIT_PLAIN, "diff", "--name-only", "--diff-filter=ACR"]
    args += [base] if base else ["--cached", "4b825dc642cb6eb9a060e54bf8d69288fbee4904"]
    return [name for name in run(args, root).stdout.split("\n") if name]


def outgoing_text(root: Path, base: str | None, ranges: list[str] | None) -> list[tuple[str, str, str]]:
    """Everything a push sends, as (source, location, text). The fixed scan and the model review share it.

    Sources: `diff` (added lines), `filename` (added or renamed file names), `untracked` (lines of
    untracked files; working-tree mode only) and `commit` (author and committer lines, then the message).
    With ranges, exactly those commits; otherwise the working tree against the base.
    """
    items: list[tuple[str, str, str]] = []
    if ranges:
        for rev in ranges:
            items += [("diff", location, text) for location, text in range_added_lines(root, rev.split())]
            items += [("filename", location, name) for location, name in range_added_paths(root, rev.split())]
        commits = [c for rev in ranges for c in outgoing_commits(root, base, rev.split())]
    else:
        items += [("diff", f"{file}:{number}", text) for file, number, text in added_lines(root, base)]
        items += [("filename", f"{name} (file name)", name) for name in tree_added_paths(root, base)]
        for file in untracked_files(root):
            name = file.relative_to(root).as_posix()
            items.append(("filename", f"{name} (file name)", name))
            if is_text(file):
                lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
                items += [("untracked", f"{name}:{number}", text) for number, text in enumerate(lines, start=1)]
        commits = outgoing_commits(root, base)
    items += [("commit", sha, text) for sha, text in commits]
    return items


def untracked_files(root: Path) -> list[Path]:
    out = run(["git", "ls-files", "--others", "--exclude-standard", "-z"], root).stdout
    return [root / name for name in out.split("\0") if name]


def outgoing_commits(root: Path, base: str | None, rev: list[str] | None = None) -> list[tuple[str, str]]:
    rev = rev or [f"{base}..HEAD" if base else "HEAD"]
    out = run(["git", "log", "--format=%H%x1f%an <%ae>%x1f%cn <%ce>%x1f%B%x1e", *rev], root).stdout
    commits = []
    for record in out.split("\x1e"):
        parts = record.strip("\n").split("\x1f")
        if len(parts) == 4:
            commits.append((parts[0][:10], "\n".join(parts[1:])))
    return commits


def public_emails(root: Path, base: str | None) -> set[str]:
    """Author and committer emails already in the pushed history are not new exposure."""
    if not base:
        return set()
    out = run(["git", "log", "--format=%ae%n%ce", base], root).stdout
    return {line.strip().lower() for line in out.splitlines() if line.strip()}


def range_public_emails(root: Path, ranges: list[str]) -> set[str]:
    """Emails the push target already has: those in the history each range is bounded by.

    `A..B` is bounded by A and `B --not T1 T2` by the tips. A bare `B` is bounded by nothing, so a
    push to an empty remote allows no email. Local tracking refs are never used, as they can be stale.
    """
    bounds: list[str] = []
    for rev in ranges:
        tokens = rev.split()
        if "--not" in tokens:
            bounds += tokens[tokens.index("--not") + 1:]
        elif ".." in tokens[0]:
            bounds.append(tokens[0].split("..", 1)[0])
    if not bounds:
        return set()
    out = run(["git", "log", "--format=%ae%n%ce", *bounds], root).stdout
    return {line.strip().lower() for line in out.splitlines() if line.strip()}


# ---------------------------------------------------------------------------------------------
# Private remotes


REMOTE_URL = re.compile(
    r"(?:https?://(?:[^@/]+@)?(?P<web>[^/:]+)/"
    r"|ssh://(?:[^@/]+@)?(?P<ssh>[^/:]+)(?::\d+)?/"
    r"|[^@/\s:]+@(?P<scp>[^:/\s]+):/?)"
    r"(?P<path>[^/\s]+/[^/\s]+?)(?:\.git)?/?"
)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def web_address(remote: str) -> str | None:
    """A checked host's web address for the repository, without credentials. Otherwise None."""
    match = REMOTE_URL.fullmatch(remote)
    if not match:
        return None
    host = (match["web"] or match["ssh"] or match["scp"]).lower()
    # A wiki has no web page at that path, so a 404 there says nothing about who can read it.
    if host not in PRIVATE_CHECK_HOSTS or match["path"].endswith(".wiki"):
        return None
    return f"https://{host}/{match['path']}"


def remote_is_private(remote: str) -> bool:
    """True only when a direct anonymous request gets a 404. Anything else, or no answer, is not private.

    A 404 alone also fits a repository that does not exist, so `remote_has_commit` must confirm it too.
    """
    url = web_address(remote)
    if url is None:
        return False
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "privacy-scan"})
    try:
        opener.open(request, timeout=REMOTE_TIMEOUT).close()
    except urllib.error.HTTPError as error:
        error.close()
        return error.code == 404
    except (OSError, ValueError, http.client.HTTPException):
        return False
    return False


def remote_has_commit(root: Path, url: str, commit: str) -> bool:
    """Whether a branch or tag on the remote, as it is now, contains the commit. Local refs can be stale."""
    if re.match(r"https?://[^/]*@", url):
        return False  # a credential in the URL must not reach a command line
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0",
           "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")}
    try:
        listed = subprocess.run(["git", "ls-remote", "--refs", "--heads", "--tags", url], cwd=root, env=env,
                                capture_output=True, text=True, errors="replace", check=False,
                                timeout=LS_REMOTE_TIMEOUT)
    except (subprocess.TimeoutExpired, OSError):
        return False
    if listed.returncode != 0:
        return False
    tips = [line.split()[0] for line in listed.stdout.splitlines() if line.strip()]
    return any(run(["git", "merge-base", "--is-ancestor", commit, tip], root).returncode == 0 for tip in tips)


def push_urls(root: Path) -> list[str]:
    """Every URL a push could reach. Empty when any remote cannot be read."""
    urls: list[str] = []
    for name in run(["git", "remote"], root).stdout.split():
        found = run(["git", "remote", "get-url", "--push", "--all", name], root)
        if found.returncode != 0 or not found.stdout.strip():
            return []
        urls += found.stdout.split()
    return urls


class RemoteHoldings:
    """What a private remote already has at the base: its text files and its commit history.

    Matching is deliberately narrower than detection, so a coincidence reads as new and gets reported:
    a term must appear in the same case as a whole word, a pattern value must match whole, and a short
    term is never held, because a short word turns up in unrelated text.
    """

    def __init__(self, root: Path, base: str, raw_terms: list[str], allowed: set[str] | None = None,
                 held: bool = True) -> None:
        self.root, self.base, self.raw_terms = root, base, raw_terms
        self.allowed = allowed or set()
        # held=False (--owned-only): skip only terms the repo owns (allow:<repo>), nothing merely held.
        self.held = held
        self.skipped_terms: set[int] = set()
        self.skipped_values: set[str] = set()
        self.skipped_identities: set[str] = set()
        self._terms: dict[int, bool] = {}
        self._values: dict[tuple[str, str], bool] = {}
        self._history: str | None = None
        self._identities: set[str] | None = None

    def holds_term(self, index: int) -> bool:
        if index not in self._terms:
            self._terms[index] = self._term_at_base(self.raw_terms[index - 1])
        if self._terms[index]:
            self.skipped_terms.add(index)
        return self._terms[index]

    def holds_value(self, category: str, value: str) -> bool:
        if not self.held:
            return False
        key = (category, value)
        if key not in self._values:
            self._values[key] = self._value_at_base(category, value)
        if self._values[key]:
            self.skipped_values.add(f"{category} {mask(value)}")
        return self._values[key]

    def without_pushed_identities(self, commit_text: str) -> str:
        """Drop an author or committer line that exactly matches one in the pushed history."""
        if not self.held:
            return commit_text
        author, committer, message = (commit_text.split("\n", 2) + ["", ""])[:3]
        if self._identities is None:
            pushed = run(["git", "log", "--format=%an <%ae>%n%cn <%ce>", self.base], self.root).stdout
            self._identities = set(pushed.splitlines())
        kept = []
        for line in (author, committer):
            if line in self._identities:
                self.skipped_identities.add(line)
            else:
                kept.append(line)
        return "\n".join([*kept, message])

    def note(self) -> str | None:
        parts = [f"term #{index}" for index in sorted(self.skipped_terms)] + sorted(self.skipped_values)
        parts += [f"commit identity {mask(line)}" for line in sorted(self.skipped_identities)]
        if not parts:
            return None
        if not self.held:
            return f"this repo owns {', '.join(parts)} (allow:<repo> in terms.txt): not reported"
        return f"private remote already holds {', '.join(parts)}: not reported (--strict reports them)"

    def _base_history(self) -> str:
        if self._history is None:
            self._history = run(["git", "log", "--format=%an <%ae>%n%cn <%ce>%n%B", self.base], self.root).stdout
        return self._history

    def _term_at_base(self, term: str) -> bool:
        if term.lower() in self.allowed:
            return True  # the allow file says this repository owns the term, short or not
        if len(term) <= SHORT_TERM or not self.held:
            return False
        grep = run(["git", "grep", "-q", "-I", "-w", "-F", "-f", "-", self.base, "--"], self.root, stdin=term + "\n")
        if grep.returncode == 0:
            return True
        return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", self._base_history()) is not None

    def _value_at_base(self, category: str, value: str) -> bool:
        # Org IDs are case-sensitive: a 15-character ID in another case is a different org.
        same = (lambda found: found == value) if category == "salesforce-org-id" \
            else (lambda found: found.lower() == value.lower())
        lines = run(["git", "grep", "-h", "-I", "-i", "-F", "-f", "-", self.base, "--"], self.root, stdin=value + "\n").stdout
        for text in (lines, self._base_history()):
            if any(same(match.group(0)) for match in PATTERNS[category].finditer(text)):
                return True
        return False


def holdings_for(root: Path, base: str | None, raw_terms: list[str], strict: bool,
                 owned_only: bool = False) -> RemoteHoldings | None:
    """Holdings only if every push URL is confirmed private and has the base. Otherwise nothing is skipped.

    owned_only skips only the terms this repo owns (allow:<repo>), never a value merely already there.
    """
    if strict or not base:
        return None
    urls = push_urls(root)
    if not urls or not all(remote_is_private(url) for url in urls):
        return None
    if not all(remote_has_commit(root, url, base) for url in urls):
        print("privacy-scan: could not confirm the private remote has the base, so nothing was skipped. "
              "Check that this session's git credentials can read it.", file=sys.stderr)
        return None
    return RemoteHoldings(root, base, raw_terms, allowed_terms(urls), held=not owned_only)


def gitleaks(root: Path, base: str | None, result: RepoResult, ranges: list[str] | None = None) -> None:
    if not shutil.which("gitleaks"):
        result.notes.append("gitleaks not installed: secret patterns were not checked")
        return
    if ranges:
        # gitleaks runs plain `git log -p`, which shows no diff for a merge, so ask for one.
        scans = [["git", f"--log-opts=--diff-merges=first-parent {r}"] for r in ranges]
    else:
        scans = [["git", "--pre-commit"], ["git", "--staged"]]
        if base:
            scans.append(["git", f"--log-opts={base}..HEAD"])
    for scan in scans:
        proc = run(["gitleaks", *scan, "--redact", "--no-banner", "--report-format", "json",
                    "--report-path", "-", "--exit-code", "0", "."], root)
        if proc.returncode != 0:
            # With --exit-code 0, leaks still exit 0, so anything else means the scan did not run.
            # An old gitleaks without the `git` command lands here too. Fail closed.
            result.findings.append(Finding(str(root), "gitleaks", " ".join(scan), "secret-scan-failed",
                                           f"gitleaks exited {proc.returncode}; upgrade it or check its output"))
            continue
        try:
            leaks = json.loads(proc.stdout or "[]")
        except ValueError:
            result.findings.append(Finding(str(root), "gitleaks", " ".join(scan), "secret-scan-failed",
                                           "gitleaks output was unreadable, so secrets were not checked"))
            continue
        for leak in leaks or []:
            where = f"{leak.get('File', '?')}:{leak.get('StartLine', '?')}"
            if leak.get("Commit"):
                where += f" @{leak['Commit'][:10]}"
            result.findings.append(Finding(str(root), "gitleaks", where, "secret", leak.get("RuleID", "secret")))


def scan_repo(path: Path, base_ref: str | None, terms: list[re.Pattern[str]], raw_terms: list[str],
              use_gitleaks: bool, strict: bool, ranges: list[str] | None = None, owned_only: bool = False) -> RepoResult:
    """Scan what is outgoing: the working tree against the base, or, with ranges, exactly those commits."""
    root = repo_root(path)
    if root is None:
        raise ValueError(f"not a git repository: {path}")
    base = resolve_base(root, base_ref)
    result = RepoResult(repo=str(root), base=base)
    if base is None:
        result.notes.append("no remote base found: scanned the whole tree as new")
    allow = range_public_emails(root, ranges) if ranges else public_emails(root, base)
    holdings = holdings_for(root, base, raw_terms, strict, owned_only)

    items = outgoing_text(root, base, ranges)
    for source, location, text in items:
        if source == "commit" and holdings:
            text = holdings.without_pushed_identities(text)
        for category, detail in scan_text(text, terms, allow, holdings):
            result.findings.append(Finding(str(root), source, redact(location, terms), category, detail))

    if use_gitleaks:
        gitleaks(root, base, result, ranges)
        for finding in result.findings:
            finding.location = redact(finding.location, terms)  # a secret's file path can hold a term
    if holdings and holdings.note():
        result.notes.append(holdings.note())
    count = {source: sum(1 for item in items if item[0] == source) for source in ("diff", "filename", "untracked", "commit")}
    result.scanned = {"addedLines": count["diff"], "fileNames": count["filename"],
                      "untrackedLines": count["untracked"], "commits": count["commit"]}
    return result


def home_forms() -> tuple[list[str], list[str]]:
    """Every way a path to the home folder can be written, longest first, and the account names.

    HOME wins where it is set, as in Git Bash on Windows; Path.home() is the fallback. On Windows a path
    can also show as C:/Users/x or /c/Users/x, so those forms count too."""
    raws = [r for r in (os.environ.get("HOME"), str(Path.home())) if r]
    forms: set[str] = set()
    users: list[str] = []
    for raw in raws:
        path = Path(raw)
        try:
            resolved = str(path.resolve())
        except OSError:
            resolved = str(path)
        for form in (raw, str(path), resolved):
            forms.add(form.rstrip("/\\") or form)
            forms.add(form.replace("\\", "/").rstrip("/") or "/")
            drive = re.match(r"([A-Za-z]):[\\/](.*)", form)
            if drive:  # Git Bash's /c/Users/x
                forms.add("/" + drive[1].lower() + "/" + drive[2].replace("\\", "/").rstrip("/"))
        if path.name and path.name not in users:
            users.append(path.name)
    # A root folder as home would turn every absolute path into ~.
    return sorted((f for f in forms if len(f.strip("/\\:")) > 2), key=len, reverse=True), users


def home_safe(text: str) -> str:
    """Text with the home folder shown as ~ and the account name as <user>: both name the person,
    and the account name also turns up in other paths, such as a temp folder. On Windows the rest of
    a home path is shown with forward slashes, as Git Bash shows it."""
    windows = os.name == "nt"
    forms, users = home_forms()
    for home in forms:
        head = text[:len(home)]
        same = head.lower() == home.lower() if windows else head == home
        rest = text[len(home):]
        if same and (rest == "" or rest[0] in ("/\\" if windows else "/")):
            text = "~" + (rest.replace("\\", "/") if windows else rest)
            break
    for user in users:
        if len(user) >= 3:
            flags = re.IGNORECASE if windows else 0
            text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(user)}(?![A-Za-z0-9])", "<user>", text, flags=flags)
    return text


def shown_path(text: str, terms: list[re.Pattern[str]]) -> str:
    """A path as output shows it: no home folder, no account name, no term."""
    return redact(home_safe(text), terms)


def redact(location: str, terms: list[re.Pattern[str]]) -> str:
    """A location with any private term in it (a file named after a client) shown by index instead."""
    for index, pattern in enumerate(terms, start=1):
        location = pattern.sub(f"[term #{index}]", location)
    return location


def scan_paths(paths: list[Path], terms: list[re.Pattern[str]], holdings: RemoteHoldings | None = None) -> RepoResult:
    """Files or folders outside git: release notes, PR bodies saved to a file, an unpacked package.

    Holdings apply only to files going to the repository's own remote, such as a PR body.
    """
    result = RepoResult(repo="(paths)", base=None)
    files = [f for p in paths for f in ([p] if p.is_file() else sorted(p.rglob("*"))) if f.is_file()]
    checked = 0
    for file in files:
        if not is_text(file):
            continue
        checked += 1
        for number, text in enumerate(file.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            for category, detail in scan_text(text, terms, set(), holdings):
                result.findings.append(Finding("(paths)", "path", redact(f"{file}:{number}", terms), category, detail))
    if holdings and holdings.note():
        result.notes.append(holdings.note())
    result.scanned = {"files": checked}
    return result


# ---------------------------------------------------------------------------------------------
# CLI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scan outgoing git changes, commit messages and given files for private identifiers "
        "and secrets. Never prints a private term. Exit 0 clean, 1 findings, 2 error.")
    parser.add_argument("--repo", action="append", type=Path, default=[], help="git repository (repeatable; default: cwd)")
    parser.add_argument("--path", action="append", type=Path, default=[], help="file or folder outside git to scan (repeatable)")
    parser.add_argument("--remote-path", action="append", type=Path, default=[],
                        help="file going to the repo's own remote, such as a PR body (repeatable; needs one repo)")
    parser.add_argument("--strict", action="store_true",
                        help="report values a private remote already holds, instead of skipping them")
    parser.add_argument("--owned-only", action="store_true",
                        help="on a confirmed private remote, skip only terms the repo owns (allow:<repo>); report "
                        "every other value, even one the remote already holds")
    parser.add_argument("--base", help="ref the remote already has (default: upstream, origin/HEAD, origin/main|master)")
    parser.add_argument("--terms", action="append", type=Path, default=[], help="private term file, one per line (repeatable)")
    parser.add_argument("--term", action="append", default=[], help="one private term (repeatable; prefer --terms so it stays out of shell history)")
    parser.add_argument("--range", action="append", default=[],
                        help="scan exactly these commits instead of the working tree, as git log takes them, "
                        "such as 'A..B' or 'B --not --remotes' (repeatable; for pre-push hooks)")
    parser.add_argument("--no-gitleaks", action="store_true", help="skip the gitleaks secret scan")
    parser.add_argument("--json", action="store_true", help="print JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repos = args.repo or ([] if args.path else [Path.cwd()])
    if args.remote_path and len(repos) != 1:
        print("privacy-scan: --remote-path needs exactly one repository", file=sys.stderr)
        return EXIT_ERROR
    legacy = legacy_files()
    if legacy:
        names = ", ".join(path.name for path in legacy)
        print(f"privacy-scan: {names} must be merged into terms.txt first, or code names and repo allows "
              "are lost. Run: python3 -I ~/.agents/skills/privacy-scan/scripts/privacy.py migrate", file=sys.stderr)
        return EXIT_ERROR
    for conflict in term_conflicts(read_terms_file(USER_TERMS)):
        print(f"privacy-scan: warning: terms.txt {conflict} both allow a term and give it a code name; "
              "it stays flagged", file=sys.stderr)
    roots = [r for r in (repo_root(p) for p in repos) if r]
    terms_list = load_terms(args.terms, args.term, roots)
    terms = compile_terms(terms_list)
    results: list[RepoResult] = []
    try:
        results += [scan_repo(p, args.base, terms, terms_list, not args.no_gitleaks, args.strict, args.range or None, args.owned_only)
                    for p in repos]
        if args.path:
            results.append(scan_paths(args.path, terms))
        if args.remote_path:
            base = resolve_base(roots[0], args.base)
            results.append(scan_paths(args.remote_path, terms, holdings_for(roots[0], base, terms_list, args.strict, args.owned_only)))
    except ValueError as error:
        print(f"privacy-scan: {error}", file=sys.stderr)
        return EXIT_ERROR
    total = sum(len(r.findings) for r in results)
    for r in results:  # paths shown with ~ and no term, so the output stays safe to paste
        r.repo = shown_path(r.repo, terms)
        for f in r.findings:
            f.repo, f.location = shown_path(f.repo, terms), shown_path(f.location, terms)
    if args.json:
        print(json.dumps({"terms": len(terms_list), "findings": total,
                          "results": [asdict(r) for r in results]}, indent=2))
    else:
        print(f"privacy-scan: {len(terms_list)} private terms loaded")
        for r in results:
            scanned = ", ".join(f"{k}={v}" for k, v in r.scanned.items())
            print(f"\n{r.repo}  base={r.base or '-'}  {scanned}")
            for note in r.notes:
                print(f"  note: {note}")
            for f in r.findings:
                print(f"  {f.category:<18} {f.source:<9} {f.location}  {f.detail}")
            if not r.findings:
                print("  clean")
        print(f"\n{total} finding(s)")
        if total:
            print("Fix: replace a term that shows a code name with that code name. Replace any other term or "
                  "value with a neutral form (privacy-scan skill, references/neutral-forms.md). Then scan again.")
    if not terms_list:
        print("privacy-scan: warning: no private terms loaded; only patterns and secrets were checked", file=sys.stderr)
    return EXIT_FINDINGS if total else EXIT_CLEAN


if __name__ == "__main__":
    sys.exit(main())
