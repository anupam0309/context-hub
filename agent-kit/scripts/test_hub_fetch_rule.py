"""Tests for hub_fetch_rule.py, on throwaway git repos."""
import importlib.util
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = importlib.util.spec_from_file_location("hub_fetch_rule", os.path.join(HERE, "hub_fetch_rule.py"))
rule = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rule)


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


class HubFetchRuleTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        # Ignore this device's Git config (commit signing, template hooks), as githooks/test_pre_push.py does.
        empty = os.path.join(self.root, "gitconfig")
        open(empty, "w").close()
        for key, value in (("GIT_CONFIG_GLOBAL", empty), ("GIT_CONFIG_NOSYSTEM", "1")):
            self.addCleanup(self.restore_env, key, os.environ.get(key))
            os.environ[key] = value
        self.clone = os.path.join(self.root, "hub")
        os.makedirs(os.path.join(self.clone, "scripts"))
        git("init", "-q", cwd=self.clone)
        git("remote", "add", "origin", "https://example.invalid/hub.git", cwd=self.clone)

    @staticmethod
    def restore_env(key, value):
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value

    def write_hub_py(self, text):
        with open(os.path.join(self.clone, "scripts", "hub.py"), "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_rule(self, mode):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = rule.main([self.clone, mode])
        return code, buffer.getvalue()

    def fetch_rules(self):
        out = subprocess.run(["git", "config", "--get-all", "remote.origin.fetch"], cwd=self.clone,
                             capture_output=True, text=True).stdout
        return out.splitlines()

    def test_skips_a_hub_without_an_index_branch(self):
        self.write_hub_py("ROOT = 1\n")
        self.assertEqual(self.run_rule("check"), (0, f"skip     {self.clone} has no search index branch yet\n"))

    def test_check_reports_then_apply_adds_once_and_drops_the_fetched_branch(self):
        self.write_hub_py('x = 1\nINDEX_BRANCH = "search-index"  # comment\n')
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
                        "--allow-empty", "-m", "x"], cwd=self.clone, check=True)
        git("update-ref", "refs/remotes/origin/search-index", "HEAD", cwd=self.clone)
        code, out = self.run_rule("check")
        self.assertEqual(code, 1)
        self.assertIn("fetches search-index", out)
        self.assertEqual(self.run_rule("apply")[0], 0)
        self.assertEqual(self.run_rule("apply")[0], 0)
        self.assertEqual(self.fetch_rules().count("^refs/heads/search-index"), 1)
        shown = subprocess.run(["git", "show-ref", "refs/remotes/origin/search-index"], cwd=self.clone,
                               capture_output=True)
        self.assertNotEqual(shown.returncode, 0)
        self.assertEqual(self.run_rule("check"), (0, f"ok       {self.clone} never fetches search-index\n"))

    def test_old_git_never_gets_the_rule(self):
        self.write_hub_py('INDEX_BRANCH = "search-index"\n')
        saved = rule.git_is_new_enough
        self.addCleanup(setattr, rule, "git_is_new_enough", saved)
        rule.git_is_new_enough = lambda: False
        code, out = self.run_rule("apply")
        self.assertEqual(code, 1)
        self.assertIn("older than 2.29", out)
        self.assertNotIn("^refs/heads/search-index", self.fetch_rules())

    def test_bad_usage(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(rule.main([self.clone]), 2)


if __name__ == "__main__":
    unittest.main()
