"""setup.sh in dry-run mode, with a fake gh on PATH. Runs in Git Bash on Windows and bash on macOS and Linux.

  python3 -I scripts/test_setup.py
"""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETUP = os.path.join(ROOT, "setup.sh")
FIXTURE = os.path.join(ROOT, "connector", "test", "fixtures", "settings.env")
# shutil.which searches PATH. Plain "bash" on Windows can start WSL's bash from System32 instead of Git Bash.
BASH = shutil.which("bash") or "bash"

FAKE_GH = """#!/usr/bin/env bash
case "$1 $2" in
  "auth status") exit 0 ;;
  "repo view") exit 1 ;;
  "api user") echo octo-owner ;;
  "api repos/"*) exit 1 ;;
esac
exit 0
"""


class DryRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        gh = os.path.join(self.bin, "gh")
        with open(gh, "w", newline="\n") as f:
            f.write(FAKE_GH)
        os.chmod(gh, 0o755)
        self.config = os.path.join(self.tmp, "config")
        shutil.copy(FIXTURE, self.config)

    def setup(self, *args):
        env = dict(os.environ, CONTEXT_HUB_CONFIG=self.config, PATH=self.bin + os.pathsep + os.environ["PATH"])
        result = subprocess.run([BASH, SETUP, "--dry-run", *args], env=env, capture_output=True, text=True)
        return result.returncode, result.stdout + result.stderr

    def test_syntax(self):
        self.assertEqual(subprocess.run([BASH, "-n", SETUP]).returncode, 0)

    def test_init_creates_private_repos(self):
        code, out = self.setup("init")
        self.assertEqual(code, 0, out)
        self.assertIn("would run: gh repo create octo-owner/hub --private", out)
        self.assertIn("would run: gh repo create octo-owner/hub-inbox --private", out)
        self.assertIn("would push the contents of", out)

    def test_approve_page_uses_a_public_pages_repo(self):
        code, out = self.setup("approve-page")
        self.assertEqual(code, 0, out)
        self.assertIn("would set APPROVE_URL", out)
        self.assertIn("would run: gh repo create octo-owner/hub-approve --public", out)
        self.assertIn("repos/octo-owner/hub-approve/pages", out)

    def test_deploy_uses_the_api_bundler(self):
        code, out = self.setup("deploy")
        self.assertEqual(code, 0, out)
        self.assertIn("functions deploy hub --no-verify-jwt --use-api --project-ref abcdefghijklmnopqrst", out)
        self.assertIn("gh variable set SUPABASE_URL --body https://abcdefghijklmnopqrst.supabase.co", out)

    def test_init_stops_before_creating_anything_without_a_git_identity(self):
        # A real run, not a dry one, on a machine where Git knows no name or email.
        calls = os.path.join(self.tmp, "gh-calls.log")
        with open(os.path.join(self.bin, "gh"), "w", newline="\n") as f:
            f.write(FAKE_GH.replace("\n", f'\necho "$*" >> "{calls.replace(os.sep, "/")}"\n', 1))
        gitconfig = os.path.join(self.tmp, "gitconfig")
        with open(gitconfig, "w", newline="\n") as f:
            f.write("[user]\n\tuseConfigOnly = true\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "EMAIL"))}
        env.update(CONTEXT_HUB_CONFIG=self.config, HOME=self.tmp, GIT_CONFIG_GLOBAL=gitconfig,
                   GIT_CONFIG_NOSYSTEM="1", PATH=self.bin + os.pathsep + os.environ["PATH"])
        with open(self.config) as f:
            before = f.read()
        result = subprocess.run([BASH, SETUP, "init"], env=env, capture_output=True, text=True)
        out = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, out)
        self.assertIn('git config --global user.name "Your Name"', out)
        self.assertIn("git config --global user.email", out)
        with open(calls) as f:
            made = f.read()
        self.assertNotIn("repo create", made, out)
        with open(self.config) as f:
            self.assertEqual(f.read(), before)

    def test_signin_pushes_the_config_from_the_connector_folder(self):
        # The Supabase CLI reads supabase/config.toml from the folder it runs in, so --workdir is not enough.
        calls = os.path.join(self.tmp, "npx-calls.log").replace(os.sep, "/")
        for name, body in (("npx", f'echo "$(pwd) :: $*" >> "{calls}"\n'), ("node", "exit 0\n")):
            path = os.path.join(self.bin, name)
            with open(path, "w", newline="\n") as f:
                f.write("#!/usr/bin/env bash\n" + body)
            os.chmod(path, 0o755)
        env = dict(os.environ, CONTEXT_HUB_CONFIG=self.config, PATH=self.bin + os.pathsep + os.environ["PATH"])
        result = subprocess.run([BASH, SETUP, "signin"], env=env, input="an-id\na-secret\n",
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with open(calls) as f:
            pushes = [line for line in f.read().splitlines() if "config push" in line]
        self.assertEqual(len(pushes), 1, pushes)
        folder = pushes[0].split(" :: ")[0]
        self.assertTrue(folder.endswith("/connector"), pushes[0])

    def test_owner_rejects_a_bad_id(self):
        code, out = self.setup("owner", "not-an-id")
        self.assertNotEqual(code, 0)
        self.assertIn("36 characters", out)

    def test_dry_run_leaves_config_alone(self):
        with open(self.config) as f:
            before = f.read()
        self.setup("init")
        self.setup("approve-page")
        with open(self.config) as f:
            self.assertEqual(f.read(), before)

    def test_unknown_command_fails(self):
        code, out = self.setup("nope")
        self.assertNotEqual(code, 0)
        self.assertIn("Unknown command", out)


if __name__ == "__main__":
    unittest.main()
