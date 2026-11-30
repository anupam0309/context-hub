"""install.sh on a fresh machine: real links, a clean check afterwards, and nothing changed when links
cannot be made.

Runs apply on a throwaway copy of the kit with a throwaway home, so no real file or repo is touched.
Runs on every OS: on Windows it needs Developer Mode or an administrator, as the kit itself does.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_bash():
    """Git Bash on Windows (a bare `bash` there can be WSL's), the PATH's bash elsewhere."""
    if os.name != "nt":
        return shutil.which("bash") or "/bin/bash"
    git = shutil.which("git")
    folder = os.path.dirname(git) if git else ""
    while folder and folder != os.path.dirname(folder):
        candidate = os.path.join(folder, "bin", "bash.exe")
        if os.path.isfile(candidate):
            return candidate
        folder = os.path.dirname(folder)
    raise unittest.SkipTest("Git Bash not found")


def can_symlink():
    """False on a Windows machine without Developer Mode or administrator rights."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.symlink(os.path.join(tmp, "target"), os.path.join(tmp, "link"))
        except (OSError, NotImplementedError):
            return False
    return True


# Variables that would point the installer at a real file outside the throwaway home.
LEAKY = ("BASH_ENV", "MSYS", "PRIVACY_SCAN_", "CONTEXT_HUB_")
needs_symlinks = unittest.skipUnless(can_symlink(), "this machine cannot create symlinks")


class FreshInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = os.path.realpath(tmp.name)
        self.home = os.path.join(base, "home")
        os.makedirs(self.home)
        self.kit = os.path.join(base, "projects", "context-hub", "agent-kit")
        shutil.copytree(ROOT, self.kit, ignore=shutil.ignore_patterns("__pycache__"))
        # The check needs a `claude` on PATH. A stand-in is enough: install.sh never runs it.
        self.bin = os.path.join(base, "bin")
        os.makedirs(self.bin)
        for name in ("claude", "claude.cmd"):
            path = os.path.join(self.bin, name)
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("#!/bin/sh\nexit 0\n")
            os.chmod(path, 0o755)

    def install(self, *args, **extra):
        # HOME is what bash reads; USERPROFILE is what Python reads on Windows.
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith(LEAKY)}
        env.update(HOME=self.home, USERPROFILE=self.home, **extra)
        env["PATH"] = self.bin + os.pathsep + env["PATH"]
        script = os.path.join(self.kit, "install.sh").replace(os.sep, "/")
        return subprocess.run([find_bash(), script, *args], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    @needs_symlinks
    def test_apply_makes_real_links_and_check_agrees(self):
        applied = self.install()
        self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
        for rel in (".claude/skills/hub", ".agents/skills/hub", ".codex/AGENTS.md"):
            self.assertTrue(os.path.islink(os.path.join(self.home, rel)), f"{rel} is not a link\n{applied.stdout}")
        checked = self.install("--check").stdout
        self.assertEqual([line for line in checked.splitlines() if "-> expected" in line], [], checked)

    def settings(self):
        return os.path.join(self.home, ".claude", "settings.json")

    @needs_symlinks
    def test_check_is_clean_right_after_a_first_install(self):
        self.install()
        checked = self.install("--check")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        with open(self.settings(), encoding="utf-8") as handle:
            written = json.load(handle)
        hooks = written["hooks"]["PreToolUse"]
        self.assertEqual(hooks[0]["matcher"], "Bash")
        self.assertIn("bash-guard.py", hooks[0]["hooks"][0]["command"])
        # Claude Code commits as the user: no co-author trailer, no PR line, no session link.
        self.assertEqual(written["attribution"], {"commit": "", "pr": "", "sessionUrl": False})

    def printed_entry(self, stdout):
        return json.loads(next(line for line in stdout.splitlines() if line.strip().startswith("{")))

    @needs_symlinks
    def test_existing_settings_are_not_edited_and_the_printed_entry_fixes_the_check(self):
        os.makedirs(os.path.dirname(self.settings()))
        with open(self.settings(), "w", encoding="utf-8") as handle:
            handle.write('{"theme": "dark"}\n')
        self.install()
        with open(self.settings(), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), '{"theme": "dark"}\n')
        checked = self.install("--check")
        self.assertEqual(checked.returncode, 1, checked.stdout)
        entry = self.printed_entry(checked.stdout)
        self.assertEqual(sorted(entry), ["attribution", "hooks"])
        with open(self.settings(), "w", encoding="utf-8") as handle:
            json.dump(dict(entry, theme="dark"), handle)
        again = self.install("--check")
        self.assertEqual(again.returncode, 0, again.stdout)

    @needs_symlinks
    def test_settings_with_the_guard_but_default_attribution_get_only_the_attribution_entry(self):
        self.install()
        with open(self.settings(), encoding="utf-8") as handle:
            guard_only = json.load(handle)
        del guard_only["attribution"]
        with open(self.settings(), "w", encoding="utf-8") as handle:
            json.dump(guard_only, handle)
        checked = self.install("--check")
        self.assertEqual(checked.returncode, 1, checked.stdout)
        self.assertIn("attribution", checked.stdout)
        entry = self.printed_entry(checked.stdout)
        self.assertEqual(list(entry), ["attribution"])
        with open(self.settings(), "w", encoding="utf-8") as handle:
            json.dump(dict(guard_only, **entry), handle)
        again = self.install("--check")
        self.assertEqual(again.returncode, 0, again.stdout)

    @needs_symlinks
    def test_settings_with_attribution_but_no_guard_get_only_the_hooks_entry(self):
        self.install()
        with open(self.settings(), encoding="utf-8") as handle:
            no_guard = json.load(handle)
        del no_guard["hooks"]
        with open(self.settings(), "w", encoding="utf-8") as handle:
            json.dump(no_guard, handle)
        checked = self.install("--check")
        self.assertEqual(checked.returncode, 1, checked.stdout)
        entry = self.printed_entry(checked.stdout)
        self.assertEqual(list(entry), ["hooks"])
        with open(self.settings(), "w", encoding="utf-8") as handle:
            json.dump(dict(no_guard, **entry), handle)
        again = self.install("--check")
        self.assertEqual(again.returncode, 0, again.stdout)

    @needs_symlinks
    def test_an_existing_attribution_value_is_named_for_replacing(self):
        self.install()
        with open(self.settings(), encoding="utf-8") as handle:
            data = json.load(handle)
        data["attribution"] = {"commit": "Co-Authored-By: someone"}
        with open(self.settings(), "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        checked = self.install("--check")
        self.assertEqual(checked.returncode, 1, checked.stdout)
        self.assertIn('replace the "attribution" value', checked.stdout)

    def test_apply_stops_before_changing_anything_when_links_fail(self):
        self.assert_stops_untouched("ln() { return 1; }\n")

    def test_apply_stops_when_only_the_home_folder_cannot_hold_links(self):
        # A home on a drive without links, while the temp folder is on one that has them.
        self.assert_stops_untouched(
            'ln() { case "${@: -1}" in "${HOME}"/*) return 1 ;; esac; command ln "$@"; }\n')

    def assert_stops_untouched(self, fake_ln):
        rules = os.path.join(self.home, ".claude", "CLAUDE.md")
        os.makedirs(os.path.dirname(rules))
        with open(rules, "w", encoding="utf-8") as handle:
            handle.write("my own rules\n")
        no_links = os.path.join(self.home, "..", "no-links.sh")
        with open(no_links, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(fake_ln)
        result = self.install(BASH_ENV=os.path.abspath(no_links).replace(os.sep, "/"))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("Nothing was changed", result.stderr)
        with open(rules, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "my own rules\n")
        self.assertEqual(os.listdir(self.home), [".claude"])


if __name__ == "__main__":
    unittest.main()
