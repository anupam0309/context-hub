"""install.sh on a fresh machine: real links, and nothing changed when links cannot be made.

Runs apply on a throwaway copy of the kit with a throwaway home, so no real file or repo is touched.
Runs on every OS: on Windows it needs Developer Mode or an administrator, as the kit itself does.
"""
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


class FreshInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = os.path.realpath(tmp.name)
        self.home = os.path.join(base, "home")
        os.makedirs(self.home)
        self.kit = os.path.join(base, "projects", "context-hub", "agent-kit")
        shutil.copytree(ROOT, self.kit, ignore=shutil.ignore_patterns("__pycache__"))

    def install(self, *args, **extra):
        # HOME is what bash reads; USERPROFILE is what Python reads on Windows.
        env = dict(os.environ, HOME=self.home, USERPROFILE=self.home, **extra)
        env.pop("MSYS", None)
        script = os.path.join(self.kit, "install.sh").replace(os.sep, "/")
        return subprocess.run([find_bash(), script, *args], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    def test_apply_makes_real_links_and_check_agrees(self):
        applied = self.install()
        self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
        for rel in (".claude/skills/hub", ".agents/skills/hub", ".codex/AGENTS.md"):
            self.assertTrue(os.path.islink(os.path.join(self.home, rel)), f"{rel} is not a link\n{applied.stdout}")
        checked = self.install("--check").stdout
        self.assertEqual([line for line in checked.splitlines() if "-> expected" in line], [], checked)

    def test_apply_stops_before_changing_anything_when_links_fail(self):
        rules = os.path.join(self.home, ".claude", "CLAUDE.md")
        os.makedirs(os.path.dirname(rules))
        with open(rules, "w", encoding="utf-8") as handle:
            handle.write("my own rules\n")
        no_links = os.path.join(self.home, "..", "no-links.sh")
        with open(no_links, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("ln() { return 1; }\n")
        result = self.install(BASH_ENV=os.path.abspath(no_links).replace(os.sep, "/"))
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("Nothing was changed", result.stderr)
        with open(rules, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "my own rules\n")
        self.assertEqual(os.listdir(self.home), [".claude"])


if __name__ == "__main__":
    unittest.main()
