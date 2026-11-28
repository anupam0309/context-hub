"""Fixtures for bash-guard.py. Run: python3 -I -m unittest discover -s hooks -p 'test_*.py'"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bash-guard.py")


def run(cmd, cwd):
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": cwd})
    return subprocess.run([sys.executable, "-I", HOOK], input=payload, capture_output=True, text=True).returncode


class BashGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = os.path.realpath(cls.tmp.name)
        cls.uv = os.path.join(root, "uv-repo")
        cls.pnpm = os.path.join(root, "pnpm-repo")
        cls.plain = os.path.join(root, "plain-repo")
        for path, files in (
            (cls.uv, ("uv.lock", "pyproject.toml")),
            (cls.pnpm, ("pnpm-lock.yaml", "package.json")),
            (cls.plain, ()),
        ):
            os.makedirs(os.path.join(path, ".git"))
            for name in files:
                open(os.path.join(path, name), "w").close()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def blocked(self, cmd, cwd):
        self.assertEqual(run(cmd, cwd), 2, cmd)

    def allowed(self, cmd, cwd):
        self.assertEqual(run(cmd, cwd), 0, cmd)

    def test_no_verify(self):
        self.blocked("git commit --no-verify -m x", self.plain)
        self.allowed("git commit -m x", self.plain)

    def test_commit_attribution(self):
        self.blocked('git commit -m "x\n\nCo-Authored-By: Someone <a@b.c>"', self.plain)
        self.blocked("git commit -F - <<'EOF'\nfix: x\n\nGenerated with some tool\nEOF", self.plain)
        self.blocked('git -C repo commit -m "x" -m "co-authored-by: a"', self.plain)
        self.allowed('git commit -m "fix: generate the report"', self.plain)
        self.allowed('git log --grep "Co-Authored-By"', self.plain)

    def test_bsd_sed_inplace(self):
        self.blocked("sed -i s/a/b/ file.txt", self.plain)
        self.allowed("sed -i '' s/a/b/ file.txt", self.plain)

    def test_npx_only_in_pnpm_repos(self):
        self.blocked("npx vitest", self.pnpm)
        self.allowed("npx vitest", self.plain)
        self.allowed("pnpm exec vitest", self.pnpm)

    def test_bare_python_only_in_uv_repos(self):
        self.blocked("python3 scripts/run.py", self.uv)
        self.allowed("python3 scripts/run.py", self.plain)
        self.allowed("uv run scripts/run.py", self.uv)

    def test_skill_scripts_are_allowed_in_uv_repos(self):
        self.allowed("python3 ~/.claude/skills/privacy-scan/scripts/scan.py --repo .", self.uv)
        self.allowed("python3 -I $HOME/.agents/skills/x/run.py", self.uv)
        other_home = "/" + "home" + "/" + "someone"  # built at runtime so path scanners do not flag the fixture
        self.allowed(f"python3 -I {other_home}/.claude/skills/x/run.py", self.uv)
        self.allowed("python3 ${HOME}/.claude/skills/x/run.py", self.uv)
        self.allowed("python3 -I ~/.agents/skills/privacy-scan/scripts/scan.py --repo .", self.uv)
        self.blocked("python3 ~/work/.claude-notes/run.py", self.uv)

    def test_exemption_is_per_python_call(self):
        self.blocked("python3 ~/.claude/skills/x/run.py && python3 scripts/run.py", self.uv)
        self.blocked("python3 scripts/run.py  # ~/.claude/x", self.uv)
        self.blocked("python3 scripts/run.py; echo python3 ~/.agents/x", self.uv)

    def test_flags_do_not_hide_a_bare_python_script(self):
        self.blocked("python3 -I scripts/run.py", self.uv)
        self.blocked("python3 -I -m pytest", self.uv)
        self.allowed("python3 -I scripts/run.py", self.plain)

    def test_sleep_polling(self):
        self.blocked("sleep 30 && gh run view", self.plain)
        self.allowed("sleep 1 && echo ok", self.plain)

    def test_python_heredoc_rewrite(self):
        self.blocked("python3 - <<'EOF'\nopen('a.txt', 'w').write('x')\nEOF", self.plain)
        self.allowed("python3 - <<'EOF'\nprint(1)\nEOF", self.plain)

    def test_force_push_to_main(self):
        self.blocked("git push --force origin main", self.plain)
        self.blocked("git push -f origin master", self.plain)
        self.blocked("git push --force-with-lease origin HEAD:main", self.plain)
        self.blocked("git push origin +main", self.plain)
        self.allowed("git push --force-with-lease origin feat/x", self.plain)
        self.allowed("git push origin main", self.plain)
        self.allowed("git push -f origin fix/main-menu", self.plain)
        self.allowed("git push --follow-tags origin main", self.plain)

    def test_whole_environment(self):
        self.blocked("env", self.plain)
        self.blocked("printenv | sort", self.plain)
        self.blocked("cd x && env", self.plain)
        self.blocked("export -p", self.plain)
        self.allowed("env FOO=1 make test", self.plain)
        self.allowed("printenv HOME", self.plain)
        self.allowed("cat .env.example", self.plain)

    def test_rm_rf(self):
        self.blocked("rm -rf build", self.plain)
        self.blocked("rm -fr build", self.plain)
        self.blocked("rm -r -f build", self.plain)
        self.blocked("sudo rm -Rf /tmp/x", self.plain)
        self.blocked("rm --recursive --force build", self.plain)
        self.allowed("rm -f one.txt", self.plain)
        self.allowed("rm -r empty-dir", self.plain)
        self.allowed("trash build", self.plain)

    def test_quoted_text_is_not_a_command(self):
        self.allowed('git commit -m "block git push --force to main"', self.plain)
        self.allowed("gh pr create --title 'Block git push --force to main'", self.plain)
        self.allowed('git commit -m "doc: never use --no-verify"', self.plain)
        self.allowed('echo "rm -rf build; env"', self.plain)
        self.blocked('git push --force origin "main"', self.plain)

    def test_heredoc_bodies_are_not_commands(self):
        self.allowed("git commit -F - <<'EOF'\nfeat: x\n\nrm -rf and env dumps are now blocked\nEOF", self.plain)
        self.allowed("cat <<EOF\nenv\nEOF", self.plain)
        self.allowed('cat <<"EOF" > notes.md\nsleep 30 && x\nEOF', self.plain)
        self.allowed("cat <<-EOF\n\trm -rf x\n\tEOF", self.plain)
        self.blocked("cat <<EOF\nx\nEOF\nrm -rf build", self.plain)
        self.blocked("cat <<'EOF'\nx\nEOF\ngit push -f origin main", self.plain)

    def test_environment_dump_variants(self):
        for cmd in ("export", "env -0", "/usr/bin/env", "command env", "set", "declare -x", "declare -p",
                    "env | sort"):
            self.blocked(cmd, self.plain)
        for cmd in ("set -euo pipefail", "export FOO=1", "declare -x FOO=1", "/usr/bin/env python3 x.py"):
            self.allowed(cmd, self.plain)

    def test_rm_rf_variants(self):
        for cmd in ("find . -name x | xargs rm -rf", "/bin/rm -rf x", "\\rm -rf x", "sudo -u root rm -rf x",
                    "xargs -0 rm -fr"):
            self.blocked(cmd, self.plain)
        self.allowed("git rm -r --cached x", self.plain)
        self.allowed("command -v rm && command -v env", self.plain)

    def test_bare_force_push(self):
        for cmd in ("git push -f", "git push --force", "git push -f origin HEAD", "git push --force-with-lease",
                    "git push --force-with-lease origin"):
            self.blocked(cmd, self.plain)
        self.allowed("git push -f origin feat/x", self.plain)
        self.allowed("git push --force-with-lease=feat/x origin feat/x", self.plain)

    def test_prefixes_do_not_hide_a_command(self):
        for cmd in ("HUSKY=0 git push -f origin main", "sudo git push --force origin main",
                    "/usr/bin/git push -f origin main", "git -C repo push -f origin main", "FOO=1 rm -rf build",
                    "HUSKY=0 git commit --no-verify -m x", "env FOO=1 rm -rf build", "timeout 5 rm -rf build",
                    "if true; then rm -rf build; fi", "{ rm -rf build; }"):
            self.blocked(cmd, self.plain)

    def test_shell_scripts_are_checked_as_commands(self):
        for cmd in ('bash -c "rm -rf build"', "sh -c 'git push -f origin main'", 'eval "git commit --no-verify -m x"',
                    'echo "$(rm -rf build)"', 'echo "`rm -rf build`"', "echo $(rm -rf build)",
                    "bash <<'EOF'\nrm -rf build\nEOF", "cat <<EOF | sh\nrm -rf build\nEOF", "zsh -lc 'env'",
                    "bash -c \"sh -c 'rm -rf build'\"", "find . -name x | xargs sh -c 'rm -rf build'",
                    "find . -name x -exec rm -rf {} \\;"):
            self.blocked(cmd, self.plain)
        self.allowed('bash -c "echo hi"', self.plain)
        self.allowed("python3 - <<'EOF'\nprint('rm -rf build')\nEOF", self.plain)

    def test_apostrophe_in_a_comment(self):
        self.blocked("# it's stale\nrm -rf build\ngrep -n 'x' f", self.plain)
        self.allowed("git commit -m \"it's fine\"  # rm -rf later", self.plain)

    def test_unbalanced_quotes_fall_back_to_raw_text(self):
        self.blocked('echo "unterminated; rm -rf build', self.plain)

    def test_shift_and_quoted_heredoc_markers_are_not_heredocs(self):
        self.blocked("echo $((1<<4))\nrm -rf build", self.plain)
        self.blocked("grep '<<EOF' x\nrm -rf build", self.plain)

    def test_line_continuations_are_joined(self):
        self.blocked("git push origin main \\\n  --force", self.plain)

    def test_continuation_inside_a_heredoc_body_does_not_eat_the_end_marker(self):
        self.blocked("cat <<EOF\nline \\\nEOF\nrm -rf build", self.plain)

    def test_text_bash_never_runs_is_not_a_command(self):
        for cmd in ("git commit -m \"$(cat <<'EOF'\nBlock `rm -rf` and `env` dumps\nEOF\n)\"",
                    "gh pr create --body \"$(cat <<'EOF'\n```\nrm -rf node_modules\n```\nEOF\n)\"",
                    "git commit -m 'docs: why `env` is blocked'",
                    'git commit -m "Block \\`rm -rf\\`"',
                    "cat <<'EOF'\n$(rm -rf build)\nEOF",
                    "cat <<\\EOF\n`rm -rf build`\nEOF"):
            self.allowed(cmd, self.plain)

    def test_text_bash_does_run_is_a_command(self):
        for cmd in ("cat <<EOF\n$(rm -rf build)\nEOF", "cat <<EOF\n`rm -rf build`\nEOF",
                    'git commit -m "$(rm -rf build)"', "echo $(echo $(rm -rf build))"):
            self.blocked(cmd, self.plain)

    def test_shell_options_before_c(self):
        for cmd in ("bash --login -c 'rm -rf x'", "bash -o pipefail -c 'rm -rf x'", "bash -e -c 'rm -rf x'",
                    "bash -euo pipefail -c 'rm -rf build'", "bash +o posix -c 'rm -rf x'",
                    "bash -eO extglob -c 'rm -rf x'"):
            self.blocked(cmd, self.plain)
        self.allowed("bash -o pipefail scripts/run.sh", self.plain)
        self.allowed("bash -euo pipefail scripts/run.sh", self.plain)

    def test_python_inline_code_is_not_a_script(self):
        self.allowed("python3 -c \"print(glob.glob('*.py'))\"", self.uv)
        self.allowed("python3 -Ic \"open('a.py')\"", self.uv)
        self.blocked("python3 -W ignore scripts/run.py", self.uv)

    def test_combined_short_no_verify(self):
        self.blocked("git commit -nm x", self.plain)
        self.blocked("git commit -an -m x", self.plain)
        self.allowed("git commit -am x", self.plain)
        self.allowed("git commit -mnote", self.plain)
        self.allowed("git commit -uno -m x", self.plain)
        self.blocked("git commit -n -m x", self.plain)

    def test_commit_message_values_are_not_flags(self):
        for cmd in ('git commit -m "feat: x" -m "- Handle empty input"', 'git commit -m "- Ignore stale files"',
                    'git commit -am "- Open the file"', "git commit --message '- Lint everything'",
                    "git commit -F -n.txt", "git commit --author '-n <a@b.c>' -m x", "git commit -m x -- -n"):
            self.allowed(cmd, self.plain)
        self.blocked('git commit -m "- Handle x" -n', self.plain)

    def test_hooks_path_override(self):
        for cmd in ("git -c core.hooksPath=/dev/null commit -m x", "git -C repo -c CORE.HOOKSPATH=x push origin feat"):
            self.blocked(cmd, self.plain)
        self.allowed("git -c user.name=x commit -m y", self.plain)

    def test_deep_nesting_is_blocked_with_a_reason(self):
        cmd = "echo " + "$(" * 3000 + "x" + ")" * 3000
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.plain})
        result = subprocess.run([sys.executable, "-I", HOOK], input=payload, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("could not read", result.stderr)
        payload = json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": cmd, "Cwd": self.plain}}})
        result = subprocess.run([sys.executable, "-I", HOOK, "antigravity"], input=payload, capture_output=True,
                                text=True)
        self.assertEqual(json.loads(result.stdout)["decision"], "deny")

    def test_non_bash_tool_is_ignored(self):
        payload = json.dumps({"tool_name": "Read", "tool_input": {"command": "git push --no-verify"}})
        code = subprocess.run([sys.executable, "-I", HOOK], input=payload, capture_output=True, text=True).returncode
        self.assertEqual(code, 0)


def call(tool, payload):
    return subprocess.run([sys.executable, "-I", HOOK, tool], input=json.dumps(payload), capture_output=True, text=True)


class Adapters(unittest.TestCase):
    """Payload shapes from each tool's hook docs (checked 2026-11-17)."""

    BAD = "git commit --no-verify -m x"

    def test_argv_list_command_is_checked(self):
        payload = {"tool_name": "Bash", "tool_input": {"command": ["git", "commit", "--no-verify", "-m", "x"]},
                   "cwd": "/tmp"}
        self.assertEqual(call("codex", payload).returncode, 2)
        payload["tool_input"]["command"] = ["bash", "-lc", "rm -rf build"]
        self.assertEqual(call("codex", payload).returncode, 2)
        payload["tool_input"]["command"] = ["bash", "-lc", "echo hi"]
        self.assertEqual(call("codex", payload).returncode, 0)

    def test_codex_matches_claude_format(self):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_use_id": "c1",
                   "tool_input": {"command": self.BAD}, "cwd": "/tmp", "turn_id": "t1"}
        result = call("codex", payload)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--no-verify", result.stderr)
        payload["tool_input"]["command"] = "ls"
        self.assertEqual(call("codex", payload).returncode, 0)

    def test_copilot_denies_on_stdout(self):
        payload = {"timestamp": 1704614400000, "cwd": "/tmp", "toolName": "bash",
                   "toolArgs": json.dumps({"command": self.BAD})}
        result = call("copilot", payload)
        self.assertEqual(result.returncode, 0)
        out = json.loads(result.stdout)
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("--no-verify", out["permissionDecisionReason"])

    def test_copilot_allows_with_no_output(self):
        for args in (json.dumps({"command": "ls"}), {"command": "ls"}):
            result = call("copilot", {"cwd": "/tmp", "toolName": "bash", "toolArgs": args})
            self.assertEqual((result.returncode, result.stdout), (0, ""))
        result = call("copilot", {"cwd": "/tmp", "toolName": "view", "toolArgs": json.dumps({"command": self.BAD})})
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_antigravity_always_returns_a_decision(self):
        payload = {"toolCall": {"name": "run_command", "args": {"CommandLine": self.BAD, "Cwd": "/tmp",
                                                                  "WaitMsBeforeAsync": 5000}},
                   "stepIdx": 19, "workspacePaths": ["/tmp"]}
        out = json.loads(call("antigravity", payload).stdout)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("--no-verify", out["reason"])
        payload["toolCall"]["args"]["CommandLine"] = "npm test"
        self.assertEqual(json.loads(call("antigravity", payload).stdout), {"decision": "allow"})
        other = {"toolCall": {"name": "view_file", "args": {"AbsolutePath": "/tmp/x"}}}
        self.assertEqual(json.loads(call("antigravity", other).stdout), {"decision": "allow"})

    def test_bad_input_is_allowed(self):
        for tool in ("claude", "codex", "copilot"):
            result = subprocess.run([sys.executable, "-I", HOOK, tool], input="not json", capture_output=True, text=True)
            self.assertEqual((result.returncode, result.stdout), (0, ""), tool)
        result = subprocess.run([sys.executable, "-I", HOOK, "antigravity"], input="", capture_output=True, text=True)
        self.assertEqual(json.loads(result.stdout), {"decision": "allow"})


if __name__ == "__main__":
    unittest.main()
