"""install.sh hook files for Codex, Copilot and Antigravity, run against a throwaway HOME.

Only --check runs here: apply also sets core.hooksPath on the real repos in repos.md.
"""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL = os.path.join(ROOT, "install.sh")
CODEX_SRC = os.path.join(ROOT, "codex", "hooks.json")
AG_SRC = os.path.join(ROOT, "antigravity", "hooks.json")


class Home(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)

    def path(self, rel):
        full = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        return full

    def install(self, *args):
        env = dict(os.environ, HOME=self.home)
        result = subprocess.run(["bash", INSTALL, *args], env=env, capture_output=True, text=True)
        return result.stdout

    def lines_for(self, out, rel):
        target = os.path.join(self.home, rel)
        return [line for line in out.splitlines() if f" {target} " in f"{line} " or f" {target}\n" in f"{line}\n"]


class InstallHookFiles(Home):

    def test_symlink_to_another_hooks_file_is_checked_not_replaced(self):
        other = self.path("other-repo/hooks.json")
        with open(other, "w") as f:
            f.write('{"hooks": {}}\n')
        os.symlink(other, self.path(".codex/hooks.json"))
        out = self.install("--check")
        lines = self.lines_for(out, ".codex/hooks.json")
        self.assertTrue(any("holds other hooks" in line for line in lines), out)
        self.assertFalse(any("-> expected" in line for line in lines), out)

    def test_dangling_link_is_relinked(self):
        os.symlink(self.path("gone.json"), self.path(".copilot/hooks/context-hub-guard.json"))
        out = self.install("--check")
        self.assertTrue(any("-> expected" in line for line in self.lines_for(out, ".copilot/hooks/context-hub-guard.json")), out)

    def test_our_link_is_ok(self):
        os.symlink(CODEX_SRC, self.path(".codex/hooks.json"))
        out = self.install("--check")
        self.assertTrue(any(line.startswith("ok") for line in self.lines_for(out, ".codex/hooks.json")), out)


class AntigravityHookFile(Home):
    """The Antigravity file is generated (~ expanded), so it is compared by content and rewritten when ours."""

    REL = ".gemini/config/hooks.json"

    def expected(self):
        with open(AG_SRC) as f:
            return f.read().replace("~/", self.home + "/")

    def current(self):
        with open(os.path.join(self.home, self.REL)) as f:
            return f.read()

    def apply_hook_file(self, mode="apply", env=None):
        """Run only install.sh's hook_file, so nothing outside the throwaway HOME changes."""
        script = "\n".join(functions("say", "backup", "link", "expand_home", "ours_copy", "hook_file")) + (
            f'\nset -u; HOME_DIR="{self.home}"; BACKUP="{self.home}/backup"; MODE={mode}; DRIFT=0\n'
            f'hook_file "{AG_SRC}" "{self.home}/{self.REL}" antigravity write\n')
        bash = shutil.which("bash") or "/bin/bash"
        return subprocess.run([bash, "-c", script], capture_output=True, text=True, check=True, env=env).stdout

    def no_jq(self):
        """A PATH with the tools hook_file uses, minus jq."""
        bin_dir = self.path("bin/x")[:-2]
        for tool in ("sed", "cat", "readlink", "mkdir", "dirname", "grep", "mv", "tr"):
            found = shutil.which(tool)
            if found and not os.path.exists(os.path.join(bin_dir, tool)):
                os.symlink(found, os.path.join(bin_dir, tool))
        return {"PATH": bin_dir}

    def test_stale_copy_without_jq_is_drift(self):
        with open(self.path(self.REL), "w") as f:
            f.write('{"context-hub-guard": {"old": "bash-guard.py antigravity"}}\n')
        out = self.apply_hook_file(mode="check", env=self.no_jq())
        self.assertIn("DRIFT", out)
        self.assertIn("jq", out)

    def test_current_copy_without_jq_is_ok(self):
        with open(self.path(self.REL), "w") as f:
            f.write(self.expected())
        out = self.apply_hook_file(mode="check", env=self.no_jq())
        self.assertTrue(out.startswith("ok"), out)

    def test_old_link_is_replaced_without_jq(self):
        os.symlink(AG_SRC, self.path(self.REL))
        self.apply_hook_file(env=self.no_jq())
        self.assertFalse(os.path.islink(os.path.join(self.home, self.REL)))
        self.assertEqual(self.current(), self.expected())

    def check_line(self):
        return " ".join(self.lines_for(self.install("--check"), self.REL))

    def test_missing_file_is_written_with_an_absolute_path(self):
        self.assertIn("DRIFT", self.check_line())
        self.apply_hook_file()
        self.assertFalse(os.path.islink(os.path.join(self.home, self.REL)))
        self.assertEqual(self.current(), self.expected())
        self.assertIn(f"{self.home}/.local/share/context-hub/hooks/bash-guard.py antigravity", self.current())
        self.assertTrue(self.check_line().startswith("ok"), self.check_line())

    def test_stale_copy_of_ours_is_rewritten(self):
        with open(self.path(self.REL), "w") as f:
            f.write('{"context-hub-guard": {"PreToolUse": [{"hooks": [{"command": '
                    '"python3 -I ~/.local/share/context-hub/hooks/bash-guard.py antigravity"}]}]}}\n')
        self.assertIn("differs", self.check_line())
        self.apply_hook_file()
        self.assertEqual(self.current(), self.expected())

    def test_old_link_to_ours_is_replaced_by_a_copy(self):
        os.symlink(AG_SRC, self.path(self.REL))
        self.assertIn("DRIFT", self.check_line())
        self.apply_hook_file()
        self.assertFalse(os.path.islink(os.path.join(self.home, self.REL)))
        self.assertEqual(self.current(), self.expected())

    def test_file_with_other_hooks_is_left_alone(self):
        other = '{"mine": {"PreToolUse": []}}\n'
        with open(self.path(self.REL), "w") as f:
            f.write(other)
        self.assertIn("holds other hooks", self.check_line())
        self.apply_hook_file()
        self.assertEqual(self.current(), other)
        shared = '{"mine": {}, "g": "bash-guard.py antigravity"}\n'
        with open(self.path(self.REL), "w") as f:
            f.write(shared)
        self.assertTrue(self.check_line().startswith("ok"), self.check_line())
        self.apply_hook_file()
        self.assertEqual(self.current(), shared)


def functions(*names):
    """Each named function's definition from install.sh, and nothing else."""
    with open(INSTALL) as f:
        lines = f.read().split("\n")
    blocks = []
    for name in names:
        start = next(i for i, line in enumerate(lines) if line.startswith(f"{name}() {{"))
        if lines[start].rstrip().endswith("}"):
            blocks.append(lines[start])
            continue
        end = next(i for i in range(start + 1, len(lines)) if lines[i] == "}")
        body = lines[start:end + 1]
        assert all(line == "" or line[0] in " \t#}" for line in body[1:]), name
        blocks.append("\n".join(body))
    return blocks


if __name__ == "__main__":
    unittest.main()
