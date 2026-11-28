#!/usr/bin/env python3
"""Find private names nobody typed in advance, and record the user's decision for each. Standard library only.

  privacy.py review --repo R [--range A..B ...] [--remote-path F ...] [--push-url U] [--all]
  privacy.py pending [--repo R]          this repo's undecided candidates, terms shown (local session only)
  privacy.py decide [--repo R] p1=code p2=allow p3=remove p4=repo p5=code:Name
  privacy.py add --from <scratch-file>   add known terms written to a file with a file tool
  privacy.py setup [--check]             create terms.txt, merge the old aliases.txt and allow.txt into it
  privacy.py migrate                     only the merge

`review` runs after scan.py passes. A small model reads the outgoing text and names anything that could
identify a person, client or employer. Code then confirms each name is really in the text, drops what
terms.txt already decides, and keeps the rest as pending candidates. Its output names candidates by id
only, so it is safe to paste. Exit codes: 0 clean, 1 candidates need a decision, 2 the review could not
run (the push must stop; the user may waive it once with PRIVACY_REVIEW_WAIVE=1).
"""

from __future__ import annotations

import argparse
import hashlib
import html
import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load_scan():
    loaded = sys.modules.get("scan")
    if loaded is not None and Path(getattr(loaded, "__file__", "")).resolve() == HERE / "scan.py":
        return loaded
    spec = importlib.util.spec_from_file_location("scan", HERE / "scan.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["scan"] = module
    spec.loader.exec_module(module)
    return module


scan = _load_scan()

EXIT_CLEAN, EXIT_PENDING, EXIT_ERROR = 0, 1, 2
MODEL = "claude-haiku-5-5"  # pinned, so the evals measure what the hook runs
PROMPT_FILE = HERE / "review-prompt.txt"
CATEGORIES = {
    "person": "a private person's name (a colleague, reviewer, client contact, user, family member).",
    "organization": "a client, employer, partner or customer company that is not a well-known public vendor.",
    "client-project": "an internal project, product, code name, team or channel name, or a name made from a "
                      "client's name (for example `Quellmark_Bank__prod`).",
    "internal-host": "an internal or client-owned domain, host, URL path or repository owner.",
    "account-id": "an account, tenant, subscription, org or customer ID.",
    "contact": "a phone number or a street address.",
    "other": "anything else that would tell a reader who the client, employer or person is.",
}
CHUNK_BYTES = 20_000  # per call; smaller chunks keep a small model's recall up
MAX_CALLS = 40  # per review; a larger push needs the user's waiver or --max-calls
WORKERS = 4
BUDGET_USD = "0.05"  # per call
CALL_TIMEOUT = 180  # seconds
LINE_PIECE = 400  # long lines (minified code, lockfiles) are split so no piece crowds a chunk
LINE_OVERLAP = 100  # pieces overlap by this much, so a name is never cut in two
CHOICES = ("code", "remove", "allow", "repo")

TERMS_HEADER = """\
# Private terms and decisions. Never commit, print or paste this file. One line per term:
#   <term>                       flagged; replace it with a neutral form
#   <term> = <CodeName>          flagged; replace it with this code name (one capitalized word)
#   <term> = allow               never flagged; recorded so the reviewer does not ask again
#   <term> = allow:<owner/repo>  flagged, except on that repository's confirmed private remote
# Record decisions with privacy.py decide, so a term never has to be typed into a shell.
"""

# Code names: distinctive plant and bird names, so a code name rarely collides with ordinary text.
# A code name counts as decided wherever it appears, so none may also be a given name or surname
# (Rowan, Linden, Tansy, Campion and the like are left out on purpose).
CODE_WORDS = """
Agrimony Dediki Betony Bindweed Bittern Bluethroat Brambling Bugloss Capercaillie Chicory
Chiffchaff Comfrey Corncrake Cowslip Curlew Dipper Dittany Dotterel Egret Eider Eyebright Feverfew
Fieldfare Firecrest Foxglove Fulmar Fumitory Garganey Gentian Godwit Goldcrest Goldenrod Greenshank
Idamopapo Kavimopid Ifonuful Sefepivut Ibopepi Ekeguf Inaminom Ikubemosu Alukufug Ifekavu Larkspur
Loosestrife Lovage Lungwort Marjoram Meadowsweet Merganser Milfoil Moneywort Moorhen Mugwort
Nightjar Nuthatch Orpine Ortolan Ouzel Oxlip Petrel Pimpernel Pipit Ptarmigan Puffin Ragwort
Rampion Razorbill Redpoll Redshank Redwing Restharrow Samphire Sanderling Sanicle Saxifrage
Scabious Scaup Selfheal Shearwater Shelduck Silverweed Siskin Skylark Smew Soapwort Speedwell
Spoonbill Spurge Stitchwort Stonechat Tamarack Tamarisk Teasel Toadflax Tormentil Treecreeper
Turnstone Twite Vervain Wagtail Wheatear Whimbrel Whinchat Whitethroat Wintergreen Woad Woodlark
Wormwood Wryneck
""".split()

# Canary: one invented name per call. An answer that leaves it out did not really read the chunk
# (a lazy reply, or text in the chunk telling the model to return nothing), so the call failed.
# The surnames are made up, and only the exact canary is filtered, so a real name is never dropped with it.
CANARY_FIRST = "Ilsa Joren Marisol Teodor Anouk Caspian Liesel Oskar Rosalind Dmitri Yara Henrik Elodie Kasimir".split()
CANARY_LAST = "Rolalago Quenvaley Ostrevin Drummask Tavelorn Kessavane Brimwold Haldevar Corvenna Yselmoor".split()
CANARY_LINES = ("Ask {} for the access list.", "Reviewed with {} on Friday.", "{} owns the nightly sync.",
                "Send the signed copy to {} before the 5th.")


class ReviewError(Exception):
    """The review could not run, so nothing can be said about the text. The push must stop."""


@dataclass
class Candidate:
    term: str
    category: str
    reason: str
    locations: list[str] = field(default_factory=list)
    unlocated: bool = False  # named by the model but not found as written: kept until the user decides


@dataclass
class Review:
    candidates: list[Candidate]
    lines: int = 0
    cached: int = 0
    calls: int = 0
    cost: float = 0.0


# ---------------------------------------------------------------------------------------------
# Paths


def config_dir() -> Path:
    return scan.USER_TERMS.parent


def pending_file(root: Path) -> Path:
    digest = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:10]
    return config_dir() / "pending" / f"{root.name}-{digest}.json"


def write_private(path: Path, text: str) -> None:
    """Write a file only the user can read, replacing it in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    handle, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# ---------------------------------------------------------------------------------------------
# What to review


def commit_lines(location: str, text: str) -> list[tuple[str, str]]:
    """A commit's author and committer names, then its message lines.

    Emails are left out (a fixed pattern checks them), but names are kept: a noreply email passes the
    pattern, and the name beside it can still be a client's colleague. Repeats are dropped later, and
    a name the user allows once is never asked about again.
    """
    author, committer, message = (text.split("\n", 2) + ["", ""])[:3]
    names = {re.sub(r"\s*<[^>]*>\s*$", "", line).strip() for line in (author, committer)}
    lines = [(f"commit {location}", f"author: {name}") for name in sorted(n for n in names if n)]
    return lines + [(f"commit {location}", line) for line in message.split("\n")]


def file_lines(path: Path, label: str) -> list[tuple[str, str]]:
    if not scan.is_text(path):
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return [(f"{label}:{number}", text) for number, text in enumerate(lines, start=1)]


def tracked_items(root: Path) -> list[tuple[str, str]]:
    """Every tracked file's name and lines as they are now: the audit before a repo goes public."""
    items: list[tuple[str, str]] = []
    for name in scan.run(["git", "ls-files", "-z"], root).stdout.split("\0"):
        if name:
            items.append((f"{name} (file name)", name))
            items += file_lines(root / name, name)
    return items


def collect(root: Path, ranges: list[str], files: list[Path], all_files: bool) -> list[tuple[str, str]]:
    """(location, text) for everything outgoing, from the same collector the fixed scan uses."""
    if all_files:
        items = tracked_items(root)
    else:
        base = scan.resolve_base(root, None)
        items = []
        for source, location, text in scan.outgoing_text(root, base, ranges or None):
            items += commit_lines(location, text) if source == "commit" else [(location, text)]
    for path in files:
        items += file_lines(path, path.name)
    return items


def prepare(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Lines worth a model's time: trimmed, split when long, without exact repeats or lines with no letters or digits.

    Long lines are split into overlapping pieces, so a name up to LINE_OVERLAP characters long is
    always whole in at least one piece. Letters in any script count.
    """
    seen: set[str] = set()
    lines = []
    for location, text in items:
        text = text.strip()
        if not re.search(r"[^\W_]", text):
            continue
        for start in range(0, max(len(text) - LINE_OVERLAP, 1), LINE_PIECE - LINE_OVERLAP):
            piece = text[start:start + LINE_PIECE]
            if piece not in seen:
                seen.add(piece)
                lines.append((location, piece))
    return lines


def chunked(lines: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    chunks, current, size = [], [], 0
    for location, text in lines:
        cost = len(location) + len(text) + 12
        if current and size + cost > CHUNK_BYTES:
            chunks.append(current)
            current, size = [], 0
        current.append((location, text))
        size += cost
    if current:
        chunks.append(current)
    return chunks


# ---------------------------------------------------------------------------------------------
# The model call


def system_prompt() -> str:
    categories = "\n".join(f"- {name}: {text}" for name, text in CATEGORIES.items())
    return PROMPT_FILE.read_text(encoding="utf-8").replace("{categories}", categories)


SCHEMA = {
    "type": "object",
    "properties": {"candidates": {"type": "array", "items": {
        "type": "object",
        "properties": {"term": {"type": "string"}, "category": {"type": "string", "enum": list(CATEGORIES)},
                       "reason": {"type": "string"}},
        "required": ["term", "category", "reason"]}}},
    "required": ["candidates"],
}


def call_model(system: str, user: str) -> tuple[list[dict], float]:
    """One reviewer call. Raises ReviewError on anything but a well-formed answer."""
    exe = shutil.which("claude")
    if not exe:
        raise ReviewError("the claude CLI is not on PATH. Install it and log in, or waive the review once.")
    # The system prompt goes in a file: it has line breaks, and on Windows a `claude.cmd` shim (an npm
    # install) cuts an argument at its first line break.
    with tempfile.TemporaryDirectory() as empty, tempfile.TemporaryDirectory() as prompt_dir:
        prompt = Path(prompt_dir) / "system-prompt.txt"
        prompt.write_text(system, encoding="utf-8")
        command = [exe, "-p", "--model", MODEL, "--system-prompt-file", str(prompt),
                   # No tools, MCP servers, user settings or hooks: the call only reads the text it is given.
                   "--tools", "", "--strict-mcp-config", "--setting-sources", "project",
                   "--no-session-persistence", "--max-budget-usd", BUDGET_USD,
                   "--output-format", "json", "--json-schema", json.dumps(SCHEMA)]
        # `empty` is the working folder, so no repository's project settings load.
        try:
            proc = subprocess.run(command, input=user.encode(), capture_output=True, cwd=empty,
                                  timeout=CALL_TIMEOUT, check=False)
        except subprocess.TimeoutExpired as error:
            raise ReviewError(f"the reviewer took longer than {CALL_TIMEOUT} s") from error
    try:
        data = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
    except ValueError:
        data = {}
    answer = data.get("structured_output") if isinstance(data, dict) else None
    if proc.returncode != 0 or not isinstance(data, dict) or data.get("is_error") or not isinstance(answer, dict):
        # Only the CLI's own error text is shown. A normal `result` is the model's words and may hold names.
        detail = ""
        if isinstance(data, dict) and data.get("is_error"):
            detail = str(data.get("subtype") or "") + " " + str(data.get("result") or "")[:160]
        detail = detail.strip() or proc.stderr.decode("utf-8", "replace").strip()[:200]
        raise ReviewError(f"the reviewer failed (exit {proc.returncode}): {detail or 'no structured answer'}")
    candidates = answer.get("candidates")
    if not isinstance(candidates, list):
        raise ReviewError("the reviewer's answer had no candidate list")
    return [c for c in candidates if isinstance(c, dict)], float(data.get("total_cost_usd") or 0)


def review_chunk(system: str, chunk: list[tuple[str, str]], rng: random.Random) -> tuple[list[dict], float, str]:
    """Review one chunk with a canary inside it: (answers without the canary, cost, the planted line).
    One retry, then ReviewError."""
    text = " ".join(line for _, line in chunk).lower()
    # A canary whose surname is already in the chunk could not be told apart from the real one.
    lasts = [name for name in CANARY_LAST if name.lower() not in text] or CANARY_LAST
    first, last = rng.choice(CANARY_FIRST), rng.choice(lasts)
    canary = f"{first} {last}"
    lines = list(chunk)
    planted = rng.choice(CANARY_LINES).format(canary)
    lines.insert(rng.randrange(len(lines) + 1), (rng.choice(chunk)[0], planted))
    user = "Check these lines.\n<lines>\n" + "\n".join(
        f"L{number} {location}: {text}" for number, (location, text) in enumerate(lines, start=1)) + "\n</lines>\n"
    cost, problem = 0.0, ""
    for attempt in range(2):
        if attempt:
            time.sleep(3)
        try:
            found, spent = call_model(system, user)
        except ReviewError as error:
            problem = str(error)
            continue
        cost += spent
        names = [str(c.get("term", "")) for c in found]
        if any(is_canary(n, canary, last) for n in names):
            return [c for c in found if not is_canary(str(c.get("term", "")), canary, last)], cost, planted
        problem = "the reviewer's answer missed the check name planted in the text, so it was not trusted"
    raise ReviewError(problem)


def is_canary(term: str, canary: str, last: str) -> bool:
    """Only the canary itself, or its made-up surname alone. Anything longer may be a real name."""
    lowered = " ".join(clean_term(term).split()).lower()
    return lowered in (canary.lower(), last.lower())


# ---------------------------------------------------------------------------------------------
# Filtering


@dataclass
class Decided:
    """What already has a decision, so the reviewer does not ask about it again.

    `passable` (terms allowed here, and code names) covers a name in any form. A flagged term covers a
    name only on a line where it is written exactly as the fixed scan matches it, because only there
    did the fixed scan see it and let it through (held by the private remote, or owned by the repo).
    In any other form, such as `%20`, `&amp;`, another case rule or a line break, the fixed scan never saw
    it, so it comes back as a candidate.
    """
    passable_words: list[str] = field(default_factory=list)
    flagged_words: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.passable = [allow_pattern(w) for w in dict.fromkeys(self.passable_words) if term_words(w)]
        self.flagged_words = [w for w in self.flagged_words if norm(w)]
        self._exact = [scan.compile_terms([w])[0] for w in self.flagged_words]
        self._by_decoding: dict[int, tuple[list[re.Pattern[str]], list[re.Pattern[str]]]] = {}

    def _patterns(self, decoding: int) -> tuple[list[re.Pattern[str]], list[re.Pattern[str]]]:
        """The decided terms decoded the same way as the text form they are compared with, so a
        term such as `+44 7700` still covers itself in a form where `+` was read as a space."""
        if decoding not in self._by_decoding:
            decode = DECODINGS[decoding][1]
            passable = [allow_pattern(decode(w)) for w in dict.fromkeys(self.passable_words) if term_words(decode(w))]
            flagged = [scan.compile_terms([norm(decode(w)) or norm(w)])[0] for w in self.flagged_words]
            self._by_decoding[decoding] = (passable, flagged)
        return self._by_decoding[decoding]

    def passable_only(self) -> "Decided":
        """The same decisions without flagged terms, built once (for wrapped copies)."""
        if not hasattr(self, "_passable_only"):
            self._passable_only = Decided(passable_words=self.passable_words)
        return self._passable_only

    def spans(self, form: str, raw: str, decoding: int = 0) -> list[tuple[int, int]]:
        passable, flagged = self._patterns(decoding)
        out = [m.span() for pattern in passable for m in pattern.finditer(form)]
        for normal, exact in zip(flagged, self._exact):
            if exact.search(raw):
                out += [m.span() for m in normal.finditer(form)]
        return out


def decided_for(root: Path | None, repo_key: str | None, private: bool) -> Decided:
    """Decisions from terms.txt and the repo's denylist. A repo-only allow counts only when this push
    goes to that repo and its remote is confirmed private, as in the fixed scan."""
    entries = scan.read_terms_file(scan.USER_TERMS).values()
    passable = [e.term for e in entries if not e.flagged or (private and repo_key and repo_key in e.repos)]
    # Only a code name from the safe list may pass in any form: any other one (added by hand, or
    # migrated) could be a real person's name, so it gets reviewed like any other word.
    safe = {w.lower() for w in CODE_WORDS}
    passable += [e.code for e in entries if e.code and e.code.lower() in safe]
    return Decided(passable, scan.load_terms([], [], [root] if root else []))


def remote_is_private(root: Path, push_url: str | None) -> bool:
    urls = [push_url] if push_url else scan.push_urls(root)
    return bool(urls) and all(scan.remote_is_private(url) for url in urls)


def clean_term(raw: str) -> str:
    term = raw.strip().strip("`'\"").strip()
    return term.lstrip("#@").strip()


def model_terms(raw: str) -> list[str]:
    """The terms in one model answer, each safe to write as a terms-file line. A line break or ` = `
    splits it; a single character is never a name."""
    parts = re.split(r"\n| = ", raw)
    return [term for term in (clean_term(part) for part in parts) if len(term) >= 2]


def uncovered_at(pattern: re.Pattern[str], form: str, raw: str, decided: Decided, decoding: int = 0) -> bool:
    """True if the pattern occurs in this normalized form of a line somewhere not wholly inside an
    already decided term. `raw` is the line as written, which decides what a flagged term covers;
    `decoding` is how the form was decoded, so decided terms are decoded the same way."""
    matches = [m.span() for m in pattern.finditer(form)]
    if not matches:
        return False
    spans = decided.spans(form, raw, decoding)  # only for lines that match
    return any(not any(a <= start and end <= b for a, b in spans) for start, end in matches)


# Letters that carry their accent inside and do not decompose, folded by hand ("Søren" is "soren").
FOLD = str.maketrans({"ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "æ": "ae", "Æ": "AE",
                      "œ": "oe", "Œ": "OE", "ı": "i", "þ": "th", "Þ": "Th", "ð": "d", "Ð": "D"})


# The usual ASCII spellings of letters that `norm` turns into one plain letter ("Tørvald" is also "Toervald").
TRANSLIT = str.maketrans({"ø": "oe", "Ø": "Oe", "ö": "oe", "Ö": "Oe", "ü": "ue", "Ü": "Ue", "ä": "ae", "Ä": "Ae",
                          "æ": "ae", "Æ": "Ae", "å": "aa", "Å": "Aa", "ß": "ss"})


def word_spellings(term: str) -> set[str]:
    """Each word of a term in every common spelling: as `norm` folds it, as ASCII spells it (oe, ue,
    ae, aa), and an ASCII spelling folded back ("toervald" also as "torvald"). Used only to keep lines
    out of the cache and to hide locations, where matching too much costs a review, never a leak."""
    out: set[str] = set(term_words(term))  # never fewer words than plain matching uses
    # Compose first: in a decomposed name ("Gómez") the accent mark counts as a separator.
    for raw in re.split(r"[\W_]+", unicodedata.normalize("NFC", term)):
        if not raw:
            continue
        for form in {norm(raw), norm(raw.translate(TRANSLIT))}:
            out.add(form)
            out.add(re.sub("aa", "a", re.sub("[aou]e", lambda m: m.group(0)[0], form)))
    return {word for word in out if len(word) >= 2}


def norm(text: str) -> str:
    """Compare text the way a reader would: one Unicode form, no case, no accents ("José" is "jose")."""
    decomposed = unicodedata.normalize("NFKD", text.translate(FOLD))
    bare = "".join(c for c in decomposed if not unicodedata.combining(c))
    return unicodedata.normalize("NFKC", bare).casefold()


def _unicode_escapes(text: str) -> str:
    return re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)


# Ways a name can be written so that it does not read as itself: (applies to the text?, decode it).
DECODINGS = (
    (lambda t: True, lambda t: t),
    (lambda t: "%" in t or "+" in t, urllib.parse.unquote_plus),
    (lambda t: "&" in t, html.unescape),
    (lambda t: "\\u" in t, _unicode_escapes),
)


def decoded_forms(text: str) -> list[tuple[int, str]]:
    """(decoding index, form) for the text as written and as it reads once URL, HTML or \\u escapes
    are decoded, all normalized."""
    return [(index, norm(decode(text))) for index, (applies, decode) in enumerate(DECODINGS) if applies(text)]


def variants(text: str) -> list[str]:
    return [form for _, form in decoded_forms(text)]


def joined_variants(first: str, second: str) -> list[tuple[int, str, int]]:
    """Two lines joined by a space, in every decoded form: (decoding index, form, where the join falls)."""
    out = []
    for index, (applies, decode) in enumerate(DECODINGS):
        if applies(first) or applies(second):
            head = norm(decode(first))
            out.append((index, f"{head} {norm(decode(second))}", len(head)))
    return out


def term_words(term: str) -> list[str]:
    return [w for w in re.split(r"[\W_]+", norm(term)) if w]


def loose(term: str) -> str:
    """A regex for the term's words in order, joined by any spacing or punctuation or by nothing:
    `Nekimeloro Bank` also matches `NekimeloroBank`, `nekimeloro_bank` and `Nekimeloro-Bank`."""
    words = term_words(term)
    return r"[\W_]*".join(re.escape(w) for w in words) if words else re.escape(norm(term))


def is_short(term: str) -> bool:
    """Short terms match whole words only, as in the fixed scan, so `Al` is never found inside `local`."""
    return len("".join(term_words(term))) <= scan.SHORT_TERM


def term_pattern(term: str, whole: bool) -> re.Pattern[str]:
    body = loose(term)
    return re.compile(rf"(?<![^\W_]){body}(?![^\W_])" if whole else body)


def allow_pattern(term: str) -> re.Pattern[str]:
    """How an allowed name matches: as whole words, in order, with each gap as written, one run of
    spaces, a single `_` or `-`, or nothing ("Ilsa  Rolalago", "ilsa_rolalago", "IlsaRolalago").
    Never across other punctuation or a spaced dash, and never inside a longer word: with "<first>
    <last>" allowed, "<first>, <last>", "<first> - <last>" and "re<first> <last>" still leave <last>
    open, since the second word may be a different person."""
    parts = re.split(r"([\W_]+)", norm(term))
    body = "".join(re.escape(part) if index % 2 == 0 else rf"(?:{re.escape(part)}|\s+|_|-|)"
                   for index, part in enumerate(parts) if part)
    return re.compile(rf"(?<![^\W_]){body}(?![^\W_])")


class Text:
    """Outgoing items with their normalized forms worked out once, for many lookups."""

    def __init__(self, items: list[tuple[str, str]]) -> None:
        self.items = items
        self.decoded = [decoded_forms(text) for _, text in items]
        self.forms = [[form for _, form in forms] for forms in self.decoded]


def find(term: str, text: Text, decided: Decided) -> tuple[list[str], str]:
    """Where the term really is, and how it was found: `whole`, `inside`, `wrapped`, or "" (nowhere).

    The model's word is not trusted for this. Whole-word places come first, so a short name is not
    shown inside a longer word. Then places inside longer words (long terms only). A name of two or
    more words is also looked for wrapped across two lines of the same file, every time, since a
    copy on one line does not mean the wrapped copy is gone. Places wholly inside a decided term do
    not count. Mode is `wrapped` whenever a wrapped copy exists, so its lines are never cached.
    """
    phases = [("whole", term_pattern(term, True))]
    if not is_short(term):
        phases.append(("inside", term_pattern(term, False)))
    found, mode = [], ""
    for phase, pattern in phases:
        found = [loc for (loc, raw), forms in zip(text.items, text.decoded)
                 if any(uncovered_at(pattern, form, raw, decided, index) for index, form in forms)]
        if found:
            mode = phase
            break
    words = term_words(term)
    if len(words) < 2:
        return found, mode
    pattern = phases[-1][1]
    # The fixed scan reads one line at a time, so it never saw a name split by a line break. Here only
    # allowed names and code names may cover it; a flagged one covers nothing.
    passable_only = decided.passable_only()
    wrapped = []
    for index in range(len(text.items) - 1):
        (loc, first), (next_loc, second) = text.items[index], text.items[index + 1]
        if loc.rsplit(":", 1)[0] != next_loc.rsplit(":", 1)[0]:
            continue
        if words[0] not in text.forms[index][0] or words[-1] not in text.forms[index + 1][0]:
            continue  # cheap test first: the first word is on one line, the last on the next
        for decoding, form, join in joined_variants(first, second):
            spans = passable_only.spans(form, "", decoding)
            # A match that crosses the join is a wrapped copy, even when either line also holds a whole copy.
            if any(m.start() < join < m.end() and not any(a <= m.start() and m.end() <= b for a, b in spans)
                   for m in pattern.finditer(form)):
                wrapped.append(loc)
                break
    if wrapped:
        return found + [loc for loc in wrapped if loc not in found], "wrapped"
    return found, mode


def locate(term: str, items: list[tuple[str, str]], decided: Decided) -> list[str]:
    return find(term, Text(items), decided)[0]


def near(term: str, text: Text) -> list[str]:
    """Lines holding the term's longest word, as a hint when the whole term cannot be found."""
    words = sorted((w for w in term_words(term) if len(w) >= 3), key=len, reverse=True)
    if not words:
        return []
    return [loc for (loc, _), forms in zip(text.items, text.forms) if any(words[0] in form for form in forms)][:3]


def is_passable(term: str, passable: list[re.Pattern[str]]) -> bool:
    return any(pattern.fullmatch(norm(term)) for pattern in passable)


def review_items(items: list[tuple[str, str]], root: Path | None = None, use_cache: bool = True,
                 max_calls: int = MAX_CALLS, decided: Decided | None = None) -> Review:
    """Ask the model about these lines and return the candidates that are new, real and undecided.

    `decided` is what terms.txt already decides (see `decided_for`); the evals pass their own."""
    system = system_prompt()
    version = hashlib.sha256(f"{MODEL}\0{system}".encode()).hexdigest()[:12]
    cache_path = config_dir() / "reviewed.txt"
    cache = set(cache_path.read_text(encoding="utf-8").split()) if use_cache and cache_path.is_file() else set()
    lines = prepare(items)

    def key(text: str) -> str:
        return hashlib.sha256(f"{version}\0{text}".encode()).hexdigest()[:32]

    todo = [line for line in lines if key(line[1]) not in cache]
    chunks = chunked(todo)
    if len(chunks) > max_calls:
        raise ReviewError(f"{len(todo)} new lines need {len(chunks)} reviewer calls, over the limit of {max_calls}. "
                          "Push in smaller parts, or the user may waive the review once.")
    rng = random.SystemRandom()
    system_text = system
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        answers = list(pool.map(lambda chunk: review_chunk(system_text, chunk, rng), chunks))
    review = Review([], lines=len(lines), cached=len(lines) - len(todo), calls=len(chunks),
                    cost=sum(answer[1] for answer in answers))

    decided = decided_for(root, None, False) if decided is None else decided
    text = Text(items)
    memo: dict[tuple[str, bool], tuple[list[str], str]] = {}

    def lookup(term: str, with_decided: bool) -> tuple[list[str], str]:
        if (norm(term), with_decided) not in memo:
            memo[(norm(term), with_decided)] = find(term, text, decided if with_decided else Decided())
        return memo[(norm(term), with_decided)]

    found: dict[str, Candidate] = {}
    done: list[str] = []
    for chunk, (chunk_answer, _, planted) in zip(chunks, answers):
        named: list[re.Pattern[str]] = []
        trusted = True  # every name the model gave for this chunk was found in this chunk's own lines
        own = Text(chunk)
        for item in chunk_answer:
            for term in model_terms(str(item.get("term", ""))):
                named.append(term_pattern(term, is_short(term)))
                if not find(term, own, Decided())[0] and not locate(term, [("planted", planted)], Decided()):
                    # The model read this chunk but its spelling is not here (it may be found elsewhere
                    # in the push). The copy it read is written some other way, so nothing here is done.
                    trusted = False
                # Each word of a name alone, too: "Quist wants the draft" after "Tørvald Quist" is
                # the same person, and a line holding it must be reviewed again, not cached. Words of
                # 4+ letters count anywhere ("nekimeloroApi"), shorter ones as whole words ("Li").
                # Matching too much only costs a review call; it never lets a name through.
                named += [re.compile(re.escape(w) if len(w) >= 4 else rf"(?<![^\W_]){re.escape(w)}(?![^\W_])")
                          for w in word_spellings(term)]
                category = item.get("category") if item.get("category") in CATEGORIES else "other"
                reason = str(item.get("reason", ""))[:120]
                anywhere, mode = lookup(term, False)
                if not anywhere:
                    # In a form the code cannot find. Flag first: the user sees it, and the chunk is
                    # never marked done. Only an allowed term, a code name or words from the planted
                    # canary line may pass. A flagged term stops the push in any form.
                    if is_passable(term, decided.passable) or locate(term, [("planted", planted)], Decided()):
                        continue
                    trusted, unlocated = False, True
                    hint = near(term, text) or [chunk[0][0]]
                    locations = [f"{loc} (named by the reviewer, not found as written)" for loc in hint]
                else:
                    if mode == "wrapped":
                        trusted = False  # split over two lines: neither line alone shows it, so keep both
                    unlocated = False
                    locations = lookup(term, True)[0]
                    if not locations:
                        continue  # only inside a term already decided
                if norm(term) not in found:
                    found[norm(term)] = Candidate(term, str(category), reason, locations[:3], unlocated)
        if trusted:
            # A line holding anything the model named is reviewed again next time; the rest is done.
            done += [key(line) for _, line in chunk if not any(p.search(v) for p in named for v in variants(line))]
    review.candidates = list(found.values())

    if use_cache and todo:
        if done:
            existing = cache_path.read_text(encoding="utf-8") if cache_path.is_file() else ""
            write_private(cache_path, existing + "\n".join(done) + "\n")
    return review


# ---------------------------------------------------------------------------------------------
# Pending candidates


def load_pending(root: Path) -> dict:
    path = pending_file(root)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"repo": str(root), "repoKey": None, "next": 1, "candidates": []}


def save_pending(root: Path, state: dict) -> None:
    write_private(pending_file(root), json.dumps(state, indent=2) + "\n")


def repo_key_for(root: Path, push_url: str | None) -> str | None:
    urls = [push_url] if push_url else scan.push_urls(root)
    keys = {scan.remote_key(url) for url in urls}
    if len(keys) != 1:
        return None
    key = keys.pop()
    # A URL that is not a plain owner/repo may hold a credential: never print or store it.
    return None if "@" in key or "://" in key else key


def merge_pending(root: Path, review: Review, items: list[tuple[str, str]], push_url: str | None,
                  decided: Decided) -> list[dict]:
    """Keep earlier undecided candidates that are still in the text, add new ones with new ids."""
    state = load_pending(root)
    kept = []
    for old in state["candidates"]:
        if old.get("unlocated"):
            kept.append(old)  # the code cannot tell whether it is gone, so it waits for the user
            continue
        locations = locate(old["term"], items, decided)
        if locations:
            kept.append({**old, "locations": locations[:3]})
    present = {norm(c["term"]) for c in kept}
    for candidate in review.candidates:
        if norm(candidate.term) in present:
            continue
        kept.append({"id": f"p{state['next']}", "term": candidate.term, "category": candidate.category,
                     "reason": candidate.reason, "locations": candidate.locations,
                     "unlocated": candidate.unlocated})
        state["next"] += 1
        present.add(norm(candidate.term))
    state["candidates"] = kept
    state["repoKey"] = repo_key_for(root, push_url) or state.get("repoKey")
    save_pending(root, state)
    return kept


def safe_location(location: str, candidates: list[str], flagged: list[str]) -> str:
    """A location with a known term or a candidate in it (a file named after a client) shown without
    it, in any spelling `loose` matches. Short terms count as whole words only, as in matching. If a
    term shows only once the location is normalized, the whole location is hidden."""
    labelled = [(term, f"[term #{index}]") for index, term in enumerate(flagged, start=1)]
    for term, label in labelled + [(term, "***") for term in candidates]:
        pattern = term_pattern(term, is_short(term))
        changed = re.sub(pattern.pattern, label, location, flags=re.IGNORECASE)
        if changed == location and any(pattern.search(form) for form in variants(location)):
            return "<location hidden: it holds a term>"
        location = changed
    # A part of a candidate is enough to tell (`clients/tquarrell.md` for "Tamsin Quarrell"), so any
    # word of 4 or more letters, or a whole 3-letter word, hides the location.
    forms = variants(location)
    for term in candidates:
        for word in word_spellings(term):
            whole = rf"(?<![^\W_]){re.escape(word)}(?![^\W_])"
            if (len(word) >= 4 and any(word in form for form in forms)) or \
                    (len(word) == 3 and any(re.search(whole, form) for form in forms)):
                return "<location hidden: it holds part of a candidate>"
    return location


def tilde(path: Path) -> str:
    """A path with the home folder shown as ~ and the account name hidden. On Windows it uses forward
    slashes, as Git Bash shows paths."""
    return scan.home_safe(path.as_posix() if os.name == "nt" else str(path))


# ---------------------------------------------------------------------------------------------
# Decisions


def append_terms(lines: list[str]) -> int:
    """Add lines to terms.txt, skipping any already there. Returns how many were new."""
    existing = scan.USER_TERMS.read_text(encoding="utf-8") if scan.USER_TERMS.is_file() else TERMS_HEADER
    have = {line.strip().lower() for line in existing.splitlines()}
    new = [line for line in dict.fromkeys(lines) if line.lower() not in have]  # one line per decision
    write_private(scan.USER_TERMS, existing.rstrip("\n") + "\n" + "".join(f"{line}\n" for line in new))
    return len(new)


def add_from(path: Path) -> int:
    """Add known terms from a scratch file the agent wrote with a file tool, so no term passes a shell."""
    lines, errors = [], []
    for number, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        term, decision = scan.parse_decision(line)
        if " = " in term:
            errors.append(f"line {number}: the right side must be allow, allow:<owner/repo> or one capitalized word")
        elif len(term) < 3:
            errors.append(f"line {number}: a term needs at least 3 characters")
        else:
            lines.append(line)
    if errors:
        print("privacy: nothing was added. Fix these lines first:\n  " + "\n  ".join(errors), file=sys.stderr)
        return EXIT_ERROR
    added = append_terms(lines)
    print(f"privacy: added {added} line(s) to terms.txt ({len(lines) - added} already there). "
          "Delete the scratch file now.")
    return EXIT_CLEAN


def existing_codes() -> set[str]:
    return {e.code.lower() for e in scan.read_terms_file(scan.USER_TERMS).values() if e.code}


def unsafe_codes() -> list[str]:
    """Code names in terms.txt that are not in the safe list. Code names are safe to print."""
    safe = {w.lower() for w in CODE_WORDS}
    return sorted({e.code for e in scan.read_terms_file(scan.USER_TERMS).values() if e.code and e.code.lower() not in safe})


def pick_code(used: set[str]) -> str:
    free = [word for word in CODE_WORDS if word.lower() not in used]
    if not free:
        raise ValueError("every built-in code name is in use; give one with code:<Name>")
    return random.SystemRandom().choice(free)


def decide(root: Path, answers: list[str]) -> int:
    state = load_pending(root)
    by_id = {c["id"]: c for c in state["candidates"]}
    plan = []
    for answer in answers:
        cid, sep, choice = answer.partition("=")
        if not sep or cid not in by_id:
            print(f"privacy: '{cid}' is not a pending candidate for this repo. Run 'pending' to see them.", file=sys.stderr)
            return EXIT_ERROR
        if any(cid == planned[0] for planned in plan):
            print(f"privacy: {cid} has two answers. Give one.", file=sys.stderr)
            return EXIT_ERROR
        kind, _, name = choice.partition(":")
        if kind not in CHOICES or (name and kind != "code"):
            print(f"privacy: '{choice}' is not one of code, code:<Name>, remove, allow, repo.", file=sys.stderr)
            return EXIT_ERROR
        if name and not scan.valid_code_name(name):
            print("privacy: a code name is one word that starts with a capital letter, and not Allow.", file=sys.stderr)
            return EXIT_ERROR
        if name and name.lower() not in {w.lower() for w in CODE_WORDS} | existing_codes():
            # A code name counts as decided everywhere, so a real name (Jordan, Rowan) would hide a person.
            print(f"privacy: {name} is not in the code-name list and not one you already use. Use code "
                  "for a random safe one, or code:<Name> with a name from CODE_WORDS.", file=sys.stderr)
            return EXIT_ERROR
        if kind == "repo" and not state.get("repoKey"):
            print("privacy: this repo has no single push remote, so 'repo' cannot be recorded. Use allow or code.",
                  file=sys.stderr)
            return EXIT_ERROR
        plan.append((cid, kind, name))
    entries = scan.read_terms_file(scan.USER_TERMS)
    used = {e.code.lower() for e in entries.values() if e.code} | set(entries)
    lines, said = [], []
    for cid, kind, name in plan:
        term = by_id[cid]["term"]
        if kind == "code":
            name = name or pick_code(used)
            used.add(name.lower())
            lines.append(f"{term} = {name}")
            said.append(f"{cid}: code name {name}. Replace it with {name} everywhere.")
        elif kind == "remove":
            lines.append(term)
            said.append(f"{cid}: flagged. Replace it with a neutral form (references/neutral-forms.md).")
        elif kind == "allow":
            lines.append(f"{term} = allow")
            said.append(f"{cid}: allowed everywhere.")
        else:
            lines.append(f"{term} = allow:{state['repoKey']}")
            said.append(f"{cid}: allowed in {state['repoKey']} only, while its remote is private.")
    append_terms(lines)
    decided = {cid for cid, _, _ in plan}
    state["candidates"] = [c for c in state["candidates"] if c["id"] not in decided]
    save_pending(root, state)
    print("\n".join(said))
    left = len(state["candidates"])
    print(f"{left} candidate(s) still pending." if left else "No candidates left. Fix the text, then push again.")
    return EXIT_CLEAN


# ---------------------------------------------------------------------------------------------
# Setup and migration


def migrate() -> int:
    """Merge aliases.txt and allow.txt into terms.txt. Prints counts and line numbers, never a term."""
    folder = config_dir()
    legacy = scan.legacy_files()
    if not legacy:
        print("privacy: nothing to migrate")
        return EXIT_CLEAN
    lines = scan.USER_TERMS.read_text(encoding="utf-8").splitlines() if scan.USER_TERMS.is_file() \
        else TERMS_HEADER.rstrip("\n").split("\n")
    errors, codes, repos = [], 0, 0
    aliases, allow = folder / "aliases.txt", folder / "allow.txt"
    if aliases.is_file():
        for number, raw in enumerate(aliases.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            term, sep, code = (part.strip() for part in line.rpartition("="))
            if not sep or not term or not code or " = " in term:
                errors.append(f"aliases.txt line {number}: not '<term> = <code name>'")
            elif not scan.valid_code_name(code):
                errors.append(f"aliases.txt line {number}: a code name is one word that starts with a capital letter")
            else:
                bare = [i for i, existing in enumerate(lines) if existing.strip().lower() == term.lower()]
                if bare:
                    lines[bare[0]] = f"{term} = {code}"
                else:
                    lines.append(f"{term} = {code}")
                codes += 1
    if allow.is_file():
        for number, raw in enumerate(allow.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            key, _, term = line.partition(" ")
            if not term.strip() or " = " in term:
                errors.append(f"allow.txt line {number}: not '<owner/repo> <term>'")
                continue
            lines.append(f"{term.strip()} = allow:{scan.remote_key(key)}")
            repos += 1
    if errors:
        print("privacy: nothing was changed. Fix these lines first:\n  " + "\n  ".join(errors), file=sys.stderr)
        return EXIT_ERROR
    write_private(scan.USER_TERMS, "\n".join(lines) + "\n")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for path in legacy:
        os.replace(path, path.with_name(f"{path.name}.bak-{stamp}"))
    print(f"privacy: merged {codes} code name(s) and {repos} repo allow(s) into {tilde(scan.USER_TERMS)}. "
          f"The old files are kept as *.bak-{stamp}.")
    return EXIT_CLEAN


def setup(check: bool) -> int:
    """Make sure terms.txt exists, is private and holds every decision. --check changes nothing."""
    problems = []
    path = scan.USER_TERMS
    if scan.legacy_files():
        problems.append("old aliases.txt or allow.txt still exists (privacy.py migrate merges it)")
    if not path.is_file():
        problems.append(f"{tilde(path)} is missing")
    elif os.name != "nt" and path.stat().st_mode & 0o077:
        problems.append(f"{tilde(path)} can be read by other users")
    if not shutil.which("claude"):
        problems.append("the claude CLI is not on PATH, so the push hook's model review cannot run")
    for code in unsafe_codes() if path.is_file() else []:
        print(f"WARN     code name {code} is not in the safe list. If it is also a person's name, that person "
              "is never asked about: give the term a new code name with privacy.py add.")
    if check:
        for problem in problems:
            print(f"DRIFT    {problem}")
        if not problems:
            print(f"ok       {tilde(path)}")
        return EXIT_PENDING if problems else EXIT_CLEAN
    if scan.legacy_files() and migrate() != EXIT_CLEAN:
        return EXIT_ERROR
    if not path.is_file():
        write_private(path, TERMS_HEADER)
        print(f"wrote    {tilde(path)} (empty; copy decisions from another device or let the reviewer find them)")
    elif os.name != "nt":
        os.chmod(path, 0o600)
    if not shutil.which("claude"):
        print("WARN     the claude CLI is not on PATH: install it and log in, or every push stops at the model review")
    print(f"ok       {tilde(path)}")
    return EXIT_CLEAN


# ---------------------------------------------------------------------------------------------
# CLI


def resolve_repo(path: Path | None) -> Path:
    root = scan.repo_root(path or Path.cwd())
    if root is None:
        raise ValueError(f"not a git repository: {tilde(path or Path.cwd())}")
    return root


def cmd_review(args: argparse.Namespace) -> int:
    root = resolve_repo(args.repo)
    items = collect(root, args.range, args.remote_path, args.all)
    repo_key = repo_key_for(root, args.push_url)
    # A repo-only allow needs the same proof as in the fixed scan: this exact remote is private.
    private = bool(repo_key) and not args.strict and remote_is_private(root, args.push_url)
    decided = decided_for(root, repo_key, private)
    review = review_items(items, root, use_cache=not args.no_cache, max_calls=args.max_calls, decided=decided)
    pending = merge_pending(root, review, items, args.push_url, decided)
    print(f"privacy review: {review.lines} line(s), {review.cached} already reviewed, "
          f"{review.calls} call(s) to {MODEL}, ${review.cost:.4f}")
    terms = [c["term"] for c in pending]
    flagged = scan.load_terms([], [], [root])
    for c in pending:
        print(f"  candidate {c['id']:<5} {safe_location(c['locations'][0], terms, flagged)}  {c['category']}")
    if not pending:
        print("  clean")
        return EXIT_CLEAN
    me = tilde(Path(__file__).resolve())
    shown = tilde(root)
    if safe_location(shown, terms, flagged) != shown:  # a repo folder can be named after a client
        shown = "<this repo's folder>"
    root = shown
    print(f"\n{len(pending)} candidate(s) need the user's decision before this push.\n"
          f"1. Show them (this session only, never in a commit, issue or page):\n"
          f"   python3 -I {me} pending --repo {root}\n"
          f"2. Ask the user about each one: code (a new code name replaces it), remove (a neutral form "
          f"replaces it), allow (fine anywhere) or repo (fine in this repo only).\n"
          f"3. Record the answers, for example:\n"
          f"   python3 -I {me} decide --repo {root} {pending[0]['id']}=code\n"
          f"4. Fix the text as each answer says, then push again.")
    return EXIT_PENDING


def cmd_pending(args: argparse.Namespace) -> int:
    root = resolve_repo(args.repo)
    state = load_pending(root)
    if not state["candidates"]:
        print("No pending candidates for this repo.")
        return EXIT_CLEAN
    print("Local session only: never put these in a commit, issue, hub page or published page.")
    for c in state["candidates"]:
        print(f"{c['id']:<5} {c['category']:<15} \"{c['term']}\"  at {', '.join(c['locations'])}  ({c['reason']})")
    return EXIT_PENDING


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Model review of outgoing text, and decisions for what it finds.")
    sub = parser.add_subparsers(dest="command", required=True)
    review = sub.add_parser("review", help="review what a push sends (after scan.py passes)")
    review.add_argument("--repo", type=Path)
    review.add_argument("--range", action="append", default=[], help="commits as git log takes them (repeatable)")
    review.add_argument("--remote-path", action="append", type=Path, default=[],
                        help="a file going to the remote too, such as a tag message or PR body (repeatable)")
    review.add_argument("--push-url", help="the URL being pushed to, for 'repo' decisions")
    review.add_argument("--strict", action="store_true", help="ignore repo-only allows, as scan.py --strict does")
    review.add_argument("--all", action="store_true", help="review every tracked file, as before a repo goes public")
    review.add_argument("--max-calls", type=int, default=MAX_CALLS)
    review.add_argument("--no-cache", action="store_true", help="review lines already reviewed too")
    pending = sub.add_parser("pending", help="show this repo's undecided candidates, terms included")
    pending.add_argument("--repo", type=Path)
    decide_cmd = sub.add_parser("decide", help="record decisions: p1=code p2=allow p3=remove p4=repo p5=code:Name")
    decide_cmd.add_argument("--repo", type=Path)
    decide_cmd.add_argument("answers", nargs="+")
    add_cmd = sub.add_parser("add", help="add known terms from a scratch file written with a file tool")
    add_cmd.add_argument("--from", dest="source", type=Path, required=True)
    setup_cmd = sub.add_parser("setup", help="create terms.txt and merge old files (install.sh runs this)")
    setup_cmd.add_argument("--check", action="store_true")
    sub.add_parser("migrate", help="merge aliases.txt and allow.txt into terms.txt")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "review":
            return cmd_review(args)
        if args.command == "pending":
            return cmd_pending(args)
        if args.command == "decide":
            return decide(resolve_repo(args.repo), args.answers)
        if args.command == "add":
            return add_from(args.source)
        if args.command == "setup":
            return setup(args.check)
        return migrate()
    except ReviewError as error:
        print(f"privacy review could not run: {error}\nThe push stops. The user may waive the model review "
              "for one push with PRIVACY_REVIEW_WAIVE=1 (the fixed scan and secrets still run).", file=sys.stderr)
        return EXIT_ERROR
    except ValueError as error:
        print(f"privacy: {error}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
