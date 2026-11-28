#!/usr/bin/env python3
"""Pre-tool-use hook for shell commands: deny commands that repeatedly failed in past sessions.

One argument names the tool whose hook format to speak (default `claude`):
  claude, codex  stdin {tool_name: "Bash", tool_input: {command}, cwd}; deny = exit 2, reason on stderr
  copilot        stdin {toolName: "bash", toolArgs: '{"command": ...}', cwd} (camelCase `preToolUse`);
                 deny = {"permissionDecision": "deny", "permissionDecisionReason"} on stdout
  antigravity    stdin {toolCall: {name: "run_command", args: {CommandLine, Cwd}}};
                 stdout {"decision": "deny" | "allow", "reason"} (a decision is required)
Formats from each tool's hook docs, checked 2026-11-17. Bad input or a non-shell tool is allowed.
"""
import json
import os
import re
import shlex
import sys

TOOL = sys.argv[1] if len(sys.argv) > 1 else "claude"


def allow():
    if TOOL == "antigravity":
        print(json.dumps({"decision": "allow"}))
    sys.exit(0)


def deny(message):
    reason = f"bash-guard: {message}"
    if TOOL == "copilot":
        print(json.dumps({"permissionDecision": "deny", "permissionDecisionReason": reason}))
        sys.exit(0)
    if TOOL == "antigravity":
        print(json.dumps({"decision": "deny", "reason": reason}))
        sys.exit(0)
    print(reason, file=sys.stderr)
    sys.exit(2)


def shell_call(data):
    """(command, cwd) when the payload is a shell command in TOOL's format, else None."""
    if TOOL in ("claude", "codex"):
        if data.get("tool_name") != "Bash":
            return None
        return (data.get("tool_input") or {}).get("command"), data.get("cwd")
    if TOOL == "copilot":
        if data.get("toolName") != "bash":
            return None
        args = data.get("toolArgs")
        if isinstance(args, str):
            args = json.loads(args)
        return (args or {}).get("command"), data.get("cwd")
    if TOOL == "antigravity":
        call = data.get("toolCall") or {}
        if call.get("name") != "run_command":
            return None
        args = call.get("args") or {}
        paths = data.get("workspacePaths") or [None]
        return args.get("CommandLine"), args.get("Cwd") or paths[0]
    print(f"bash-guard: unknown tool '{TOOL}', nothing checked", file=sys.stderr)
    return None


try:
    call = shell_call(json.load(sys.stdin))
except Exception:
    call = None
if call is None:
    allow()

raw = call[0]
if isinstance(raw, list):
    raw = shlex.join(str(part) for part in raw)
cmd = raw if isinstance(raw, str) else ""
cwd = call[1] if isinstance(call[1], str) and call[1] else os.getcwd()


def has_up(name, manifest):
    """True when a directory between cwd and the repo root holds `name` next to `manifest`.

    The search stops at the repo root (the first directory holding .git), so a stray lockfile in a
    parent folder such as ~/Workspace/github cannot change the rules for every repo below it. It
    still walks past nested manifests, so a workspace-root lock covers its sub-packages.
    """
    d = os.path.abspath(cwd)
    while True:
        if os.path.exists(os.path.join(d, name)) and os.path.exists(os.path.join(d, manifest)):
            return True
        if os.path.exists(os.path.join(d, ".git")):
            return False
        parent = os.path.dirname(d)
        if parent == d:
            return False
        d = parent


# How the command is read: heredoc bodies and comments are dropped (a body fed to a shell is read as
# commands), the rest is split into words with shlex, then into simple commands at ; & | ( ) and
# newlines. Wrappers (sudo, xargs, env, VAR=x ...) are peeled off, and scripts run by `sh -c`, `eval`,
# `find -exec`, $(...) and backticks are read as commands too. Quoted prose is one word, so a commit
# message that names a command is not that command. Unbalanced quotes fall back to splitting the raw
# text on separators, which is stricter.
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
WRAPPERS = {  # wrapper -> its options that take a value
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-D", "-U"},
    "doas": {"-u", "-C"},
    "xargs": {"-n", "-I", "-L", "-P", "-d", "-E", "-s", "-a", "-J", "-R", "-S"},
    "nice": {"-n"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "exec": {"-a"},
    "nohup": set(), "time": set(), "builtin": set(), "command": set(),
}
KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}"}
ASSIGN = re.compile(r"[A-Za-z_]\w*=")
# Groups: 1 the - of <<-, then the end marker as 'TAG' or "TAG" (2 quote, 3 tag), \TAG (4) or TAG (5).
HEREDOC_OP = re.compile(r"<<(-?)[ \t]*(?:(['\"])([\w.@/+-]+)\2|\\([\w.@/+-]+)|([\w.@/+-]+))")
MAX_DEPTH = 4


def unwrap(words):
    """The words of the command a wrapper or assignment prefix runs. `env` with no command stays."""
    words = list(words)
    while words:
        name = os.path.basename(words[0])
        if ASSIGN.match(words[0]) or words[0] in KEYWORDS:
            words.pop(0)
        elif name == "command" and words[1:2] in (["-v"], ["-V"]):
            return words
        elif name == "env":
            i = 1
            while i < len(words) and (ASSIGN.match(words[i]) or words[i].startswith("-")):
                i += 2 if words[i] in ("-u", "-S", "-C", "-P") else 1
            if i >= len(words):
                return words
            words = words[i:]
        elif name in WRAPPERS:
            i = 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in WRAPPERS[name] else 1
            i += 1 if name == "timeout" else 0
            if i >= len(words):
                return words
            words = words[i:]
        else:
            return words
    return words


def feeds_shell(before, rest_of_line):
    """A heredoc whose command is a shell or eval, or whose line pipes into a shell."""
    seg = unwrap(w.strip("'\"") for w in re.split(r"[;&|(\n]", before)[-1].split())
    if seg and os.path.basename(seg[0]) in SHELLS | {"eval", "source", "."}:
        return True
    return bool(re.search(r"\|\s*(?:\S*/)?(?:" + "|".join(SHELLS) + r")\b", rest_of_line))


def closing_backtick(text, i):
    """Index of the unescaped backtick that closes the one before i (len(text) if none)."""
    while i < len(text) and text[i] != "`":
        i += 2 if text[i] == "\\" else 1
    return i


def scan(text, i=0, stop=None):
    """Walk the text as a shell reads it. Returns (code, bodies, subs, end):
    code   the text with comments, heredoc bodies and $(...)/backtick scripts removed, unquoted
           newlines turned into `;` and line continuations joined
    bodies (heredoc body, a shell runs it, its delimiter was quoted)
    subs   scripts the shell runs for $(...) and backticks, outside single quotes
    end    where scanning stopped: the `)` that closes a $( when stop is ")", else len(text)"""
    out, bodies, subs, pending = [], [], [], []
    n, quote, arith, parens = len(text), None, 0, 0
    while i < n:
        c = text[i]
        if quote == "'":
            quote = None if c == "'" else quote
            out.append(c)
            i += 1
        elif c == "\\":
            out.append(" " if text.startswith("\\\n", i) else text[i:i + 2])
            i += 2
        elif (c == "$" and text.startswith("$(", i) and not text.startswith("$((", i)) or c == "`":
            if c == "`":
                end = closing_backtick(text, i + 1)
                subs.append(text[i + 1:end].replace("\\`", "`"))
            else:
                end = scan(text, i + 2, ")")[3]
                subs.append(text[i + 2:end])
            out.append("_sub_")
            i = end + 1
        elif quote == '"':
            quote = None if c == '"' else quote
            out.append(c)
            i += 1
        elif c in "'\"":
            quote = c
            out.append(c)
            i += 1
        elif text.startswith("$((", i):
            arith += 1
            out.append("$((")
            i += 3
        elif arith and text.startswith("))", i):
            arith -= 1
            out.append("))")
            i += 2
        elif stop == ")" and c in "()" and not arith:
            if c == ")" and parens == 0:
                return "".join(out), bodies, subs, i
            parens += 1 if c == "(" else -1
            out.append(c)
            i += 1
        elif c == "#" and (i == 0 or text[i - 1] in " \t\n;&|()"):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("<<<", i):
            out.append("<<<")
            i += 3
        elif not arith and (m := HEREDOC_OP.match(text, i)):
            end = text.find("\n", m.end())
            shell = feeds_shell("".join(out), text[m.end():n if end < 0 else end])
            pending.append((m.group(1) == "-", m.group(3) or m.group(4) or m.group(5), shell, m.group(5) is None))
            out.append(text[i:m.end()])
            i = m.end()
        elif c == "\n":
            out.append(" ; ")
            i += 1
            for strip, tag, shell, quoted in pending:
                body = []
                while i < n:
                    j = text.find("\n", i)
                    j = n if j < 0 else j
                    line, i = text[i:j], j + 1
                    if (line.lstrip("\t") if strip else line) == tag:
                        break
                    body.append(line)
                bodies.append(("\n".join(body), shell, quoted))
            pending = []
        else:
            out.append(c)
            i += 1
    return "".join(out), bodies, subs, n


def body_subs(body):
    """Scripts in an unquoted-delimiter heredoc body: $(...) and backticks expand there, quotes do not."""
    subs, i = [], 0
    while i < len(body):
        if body[i] == "\\":
            i += 2
        elif body.startswith("$(", i) and not body.startswith("$((", i):
            end = scan(body, i + 2, ")")[3]
            subs.append(body[i + 2:end])
            i = end + 1
        elif body[i] == "`":
            end = closing_backtick(body, i + 1)
            subs.append(body[i + 1:end].replace("\\`", "`"))
            i = end + 1
        else:
            i += 1
    return subs


def split_commands(tokens):
    """Simple commands from shlex tokens: separators split them, redirections and their targets go."""
    cmds, cur, skip = [], [], False
    for tok in tokens:
        if skip:
            skip = False
        elif tok and set(tok) <= set("<>&|") and set(tok) & set("<>"):
            if cur and cur[-1].isdigit():
                cur.pop()
            skip = True
        elif tok and set(tok) <= set(";&|()"):
            if cur:
                cmds.append(cur)
            cur = []
        else:
            cur.append(tok)
    return cmds + ([cur] if cur else [])


def analyze(text, depth=0):
    """[(words, has_next)] for every simple command the text runs, nested scripts included."""
    if depth > MAX_DEPTH:
        return []
    try:
        code, bodies, subs, _ = scan(text)
        lex = shlex.shlex(code, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""
        cmds = split_commands(list(lex))
    except ValueError:
        parts = re.split(r"[;&|()`\n]+", text.replace("\\\n", " "))
        cmds = [[w.strip("'\"") for w in p.split()] for p in parts if p.split()]
        bodies, subs = [], []
    found = []
    for body, shell, quoted in bodies:
        if shell:
            found += analyze(body, depth + 1)
        elif not quoted:
            subs += body_subs(body)
    for script in subs:
        found += analyze(script, depth + 1)
    for i, words in enumerate(cmds):
        found += expand(words, depth, i < len(cmds) - 1)
    return found


SHELL_VALUE_OPTS = {"--rcfile", "--init-file"}


def expand(words, depth, has_next):
    found = []
    words = unwrap(words)
    if not words:
        return found
    words = [os.path.basename(words[0])] + words[1:]
    name, args = words[0], words[1:]
    if name in SHELLS:
        i, has_c = 0, False
        while i < len(args):
            a = args[i]
            if a in SHELL_VALUE_OPTS:
                i += 2
            elif a.startswith("--"):
                i += 1
            elif a[:1] in "-+" and len(a) > 1:
                has_c = has_c or (a[0] == "-" and "c" in a[1:])
                i += 1 + sum(ch in "oO" for ch in a[1:])  # -o and -O each take the next word
            else:
                if has_c:
                    found += analyze(a, depth + 1)
                break
    elif name == "eval":
        found += analyze(" ".join(args), depth + 1)
    elif name == "find":
        for i, a in enumerate(args):
            if a in ("-exec", "-execdir", "-ok", "-okdir"):
                rest = args[i + 1:]
                end = next((j for j, r in enumerate(rest) if r in (";", "+")), len(rest))
                found += expand(rest[:end], depth + 1, False)
    return found + [(words, has_next)]


# A skill's own script (~/.claude/... or ~/.agents/...) is not the repo's, so uv's rule skips it.
AGENT_HOME = r"[\"']?(?:~|\$HOME|\$\{HOME\}|/Users/[^/\s]+|/home/[^/\s]+)/\.(?:claude(?:-[\w-]+)?|agents|gemini|copilot|codex)/"


def git_sub(args):
    """(subcommand, its args, the -c settings given to git) after git's own options."""
    i, configs = 0, []
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "-c" and i + 1 < len(args):
            configs.append(args[i + 1])
        i += 2 if args[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
    return (args[i], args[i + 1:], configs) if i < len(args) else ("", [], configs)


def force_push_to_main(args):
    """A force push that names main, master or HEAD, or names no branch (the current one may be main)."""
    words, i = [], 0
    while i < len(args):
        if args[i] in ("-o", "--push-option", "--repo", "--receive-pack", "--exec"):
            i += 2
            continue
        words.append(args[i])
        i += 1
    force = any(w in ("--force", "--force-with-lease") or w.startswith("--force-with-lease=")
                or re.fullmatch(r"-[a-zA-Z]*f[a-zA-Z]*", w) for w in words)
    refspecs = [w for w in words if not w.startswith("-")][1:]
    for spec in refspecs:
        dst = spec.lstrip("+").split(":")[-1].removeprefix("refs/heads/")
        if (force or spec.startswith("+")) and dst in ("main", "master", "HEAD"):
            return True
    return force and not refspecs


COMMIT_VALUE_OPTS = {"--message", "--file", "--author", "--date", "--trailer", "--fixup", "--squash", "--cleanup",
                     "--reuse-message", "--reedit-message", "--template"}


def commit_skips_hooks(args):
    """-n in a short flag group (-n, -nm, -an). Values are skipped: the rest of a group after a flag
    that takes one (-mnote, -uno), the next word after -m, -F, -C, -c, -t or a long value option."""
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            break
        if a in COMMIT_VALUE_OPTS:
            i += 1
        elif a.startswith("-") and not a.startswith("--") and len(a) > 1:
            for k, ch in enumerate(a[1:]):
                if ch == "n":
                    return True
                if ch in "mFCct":
                    i += 1 if k == len(a) - 2 else 0
                    break
                if ch in "uS":  # optional value, attached only
                    break
    return False


def check(words, has_next):
    """The message for a blocked simple command, or None."""
    name, args = words[0], words[1:]
    if name == "sed" and "-i" in args:
        k = args.index("-i")
        if k + 1 >= len(args) or args[k + 1] != "":
            return "BSD sed on macOS needs an explicit backup suffix: use `sed -i '' ...`, or better, the Edit tool."
    if name == "npx" and has_up("pnpm-lock.yaml", "package.json"):
        return "This repo uses pnpm (pnpm-lock.yaml found): use `pnpm exec <bin>` or `pnpm dlx`, not npx."
    if re.fullmatch(r"python3?", name) and has_up("uv.lock", "pyproject.toml"):
        i = 0
        inline = False
        while i < len(args) and not inline:
            a = args[i]
            i += 1
            if a.startswith("-") and not a.startswith("--") and len(a) > 1:
                for k, ch in enumerate(a[1:]):  # a flag group such as -Ic or -IW ignore
                    if ch == "m":
                        return "This repo uses uv (uv.lock found): run scripts with `uv run ...`, not bare python."
                    if ch == "c":  # inline code, not a script
                        inline = True
                        break
                    if ch in "WX":  # takes a value: the rest of the group, or the next word
                        i += 1 if k == len(a) - 2 else 0
                        break
                continue
            if a.startswith("-"):
                continue
            if re.search(r"\.py\b", a) and not re.match(AGENT_HOME, a):
                return "This repo uses uv (uv.lock found): run scripts with `uv run ...`, not bare python."
            break
    if name == "git":
        sub, sub_args, configs = git_sub(args)
        if sub in ("commit", "push") and any(c.lower().startswith("core.hookspath=") for c in configs):
            return "Do not skip git hooks. Fix whatever the hook reports instead of moving core.hooksPath."
        if sub in ("commit", "push") and "--no-verify" in sub_args or sub == "commit" and commit_skips_hooks(sub_args):
            return "Do not skip git hooks. Fix whatever the hook reports instead of using --no-verify."
        if sub == "push" and force_push_to_main(sub_args):
            return "Never force-push to main or master, or with no branch named."
    if (name == "env"
            or name == "printenv" and all(a in ("-0", "--null") for a in args)
            or name == "export" and all(a == "-p" for a in args)
            or name == "set" and not args
            or name in ("declare", "typeset") and all(a.startswith("-") for a in args)
            and (not args or any(set(a[1:]) & set("px") for a in args))):
        return "Never print the whole environment. Check one named variable and redact its value."
    if name == "rm":
        flags = args[:args.index("--")] if "--" in args else args
        short = [a[1:] for a in flags if a.startswith("-") and not a.startswith("--")]
        recursive = any(set(s) & set("rR") for s in short) or "--recursive" in flags
        if recursive and (any("f" in s for s in short) or "--force" in flags):
            return "Delete with `trash`, not `rm -rf`."
    if name == "sleep" and has_next and args and re.match(r"(?:[2-9]|\d{2,})\b", args[0]):
        return "Don't sleep-poll. Use run_in_background with a completion notification, or the Monitor tool."
    return None


# Rules on the whole text: these words matter wherever they appear, heredoc bodies included.
RAW_RULES = [
    (
        r"(?is)\bgit\b[^\n|;&]*\bcommit\b[\s\S]*(?:co-authored-by|generated with)",
        "No Co-Authored-By or \"Generated with\" attribution in commits. Remove it and retry.",
    ),
    (
        r"\bpython3?\b[^\n]*<<[^\n]*(?:\n[\s\S]*)?open\([^)]*['\"][wa]",
        "Don't rewrite files with python heredocs. Use the Edit or Write tool.",
    ),
]

try:  # deny() exits with SystemExit, which this does not catch
    for words, has_next in analyze(cmd):
        message = check(words, has_next)
        if message:
            deny(message)
except Exception as error:  # for example RecursionError on deeply nested $(...)
    deny(f"could not read this command ({type(error).__name__}). Split it into simpler commands.")
for pattern, message in RAW_RULES:
    if re.search(pattern, cmd):
        deny(message)

allow()
