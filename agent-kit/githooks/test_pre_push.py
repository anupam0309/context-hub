"""Tests for the shared pre-push hook, against throwaway repos, a local bare remote and a fake HOME."""
import os
import random
import shutil
import string
import subprocess
import tempfile
import unittest

HOOKS = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(os.path.dirname(HOOKS), "skills", "privacy-scan")
FAKE_CLAUDE = os.path.join(SKILL, "tests", "fake_claude.py")
# Built at runtime, so no private-looking term, name or secret sits in this file.
TERM = "zz" + "orchid" + "zz"
PERSON = "Qe" + "lvin " + "Dra" + "xmoor"
SECRET = "ghp_" + "".join(random.Random(7).choices(string.ascii_letters + string.digits, k=36))


def canary_last_names():
    with open(os.path.join(SKILL, "scripts", "privacy.py")) as handle:
        for line in handle:
            if line.startswith("CANARY_LAST = "):
                return line.split('"')[1]
    raise AssertionError("CANARY_LAST not found in privacy.py")


@unittest.skipUnless(shutil.which("gitleaks"), "gitleaks is not installed")
class PrePush(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(self.home, ".config", "privacy-scan"))
        os.makedirs(os.path.join(self.home, ".agents", "skills"))
        os.symlink(SKILL, os.path.join(self.home, ".agents", "skills", "privacy-scan"))
        self.write_terms(TERM + "\n")
        empty = os.path.join(self.tmp, "gitconfig")
        open(empty, "w").close()
        # A fake model reviewer that names every capitalized two-word name it is shown.
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(bin_dir)
        fake = os.path.join(bin_dir, "claude")
        with open(fake, "w") as handle:
            handle.write(f'#!/bin/sh\nexec "{shutil.which("python3")}" "{FAKE_CLAUDE}" "$@"\n')
        os.chmod(fake, 0o755)
        self.calls = os.path.join(self.tmp, "calls.jsonl")
        self.env = {
            "HOME": self.home,
            "PATH": bin_dir + os.pathsep + os.environ["PATH"],
            "GIT_CONFIG_GLOBAL": empty,
            "GIT_CONFIG_NOSYSTEM": "1",
            "FAKE_CANARY_LAST": canary_last_names(),
            "FAKE_CLAUDE_LOG": self.calls,
        }
        remote = os.path.join(self.tmp, "remote.git")
        self.repo = os.path.join(self.tmp, "work")
        self.git("init", "-q", "--bare", "-b", "main", remote, cwd=self.tmp)
        self.git("clone", "-q", remote, self.repo, cwd=self.tmp)
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        self.commit("README.md", "start\n")
        self.git("push", "-q", "-u", "origin", "main")
        self.git("config", "core.hooksPath", HOOKS)

    def write_terms(self, text):
        with open(os.path.join(self.home, ".config", "privacy-scan", "terms.txt"), "w") as handle:
            handle.write(text)

    def git(self, *args, cwd=None, extra=None):
        env = dict(self.env, **(extra or {}))
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=env, capture_output=True, text=True)

    def commit(self, name, text):
        with open(os.path.join(self.repo, name), "w") as handle:
            handle.write(text)
        self.git("add", name)
        self.git("commit", "-q", "-m", f"add {name}")

    def push(self, extra=None):
        return self.git("push", "origin", "main", extra=extra)

    def test_clean_push_passes(self):
        self.commit("notes.md", "A plain note about retries.\n")
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_private_term_stops_the_push(self):
        self.commit("notes.md", f"Met the {TERM} team today.\n")
        result = self.push()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("term #1", result.stdout + result.stderr)

    def test_missing_terms_file_stops_the_push(self):
        os.remove(os.path.join(self.home, ".config", "privacy-scan", "terms.txt"))
        self.commit("notes.md", "A plain note.\n")
        result = self.push()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("terms file is missing", result.stderr)

    def test_an_empty_terms_file_is_enough_because_the_reviewer_runs(self):
        self.write_terms("# nothing yet\n")
        self.commit("notes.md", "A plain note.\n")
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(os.path.exists(self.calls))

    # The model review runs after the fixed checks pass.

    def test_a_name_nobody_listed_stops_the_push_by_id(self):
        self.commit("notes.md", f"met {PERSON} today.\n")
        result = self.push()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("candidate p1", result.stdout)
        self.assertNotIn(PERSON, result.stdout + result.stderr)

    def test_a_known_term_stops_the_push_before_any_model_call(self):
        self.commit("notes.md", f"Met the {TERM} team today.\n")
        self.assertNotEqual(self.push().returncode, 0)
        self.assertFalse(os.path.exists(self.calls))

    def test_a_reviewer_that_cannot_run_stops_the_push(self):
        self.commit("notes.md", "A plain note.\n")
        result = self.push(extra={"FAKE_CLAUDE_MODE": "fail"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PRIVACY_REVIEW_WAIVE=1", result.stderr)

    def test_review_waiver_skips_only_the_model(self):
        self.commit("notes.md", f"met {PERSON} today.\n")
        waived = self.push(extra={"PRIVACY_REVIEW_WAIVE": "1"})
        self.assertEqual(waived.returncode, 0, waived.stdout + waived.stderr)
        self.commit("more.md", f"Met the {TERM} team today.\n")
        self.assertNotEqual(self.push(extra={"PRIVACY_REVIEW_WAIVE": "1"}).returncode, 0)

    def test_the_tagger_name_is_scanned(self):
        self.git("tag", "-a", "v3", "-m", "plain notes", extra={"GIT_COMMITTER_NAME": f"{TERM} person"})
        result = self.git("push", "origin", "v3")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("term #1", result.stdout + result.stderr)

    def test_a_tagger_email_alone_does_not_stop_the_push(self):
        email = "person" + "@" + "mailbox.io"
        self.git("tag", "-a", "v4", "-m", "plain notes", extra={"GIT_COMMITTER_EMAIL": email})
        result = self.git("push", "origin", "v4")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_name_in_a_tag_message_is_reviewed(self):
        self.git("tag", "-a", "v2", "-m", f"release notes from {PERSON}")
        result = self.git("push", "origin", "v2")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("candidate p1", result.stdout)

    def test_repo_hook_runs_after_shared_checks(self):
        own = os.path.join(self.repo, ".githooks", "pre-push")
        os.makedirs(os.path.dirname(own))
        with open(own, "w") as handle:
            handle.write("#!/bin/sh\necho 'repo check failed' >&2\nexit 1\n")
        os.chmod(own, 0o755)
        self.commit("notes.md", "A plain note.\n")
        result = self.push()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("repo check failed", result.stderr)

    def test_a_term_a_later_commit_removed_still_stops_the_push(self):
        self.commit("notes.md", f"Met the {TERM} team today.\n")
        self.commit("notes.md", "A plain note.\n")
        self.assertNotEqual(self.push().returncode, 0)

    def test_a_branch_that_is_not_checked_out_is_scanned(self):
        self.git("checkout", "-q", "-b", "side")
        self.commit("side.md", f"Met the {TERM} team today.\n")
        self.git("checkout", "-q", "main")
        self.assertNotEqual(self.git("push", "origin", "side").returncode, 0)

    def test_untracked_files_do_not_block_a_clean_push(self):
        with open(os.path.join(self.repo, "draft.md"), "w") as handle:
            handle.write(f"{TERM}\n")
        self.commit("notes.md", "A plain note.\n")
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_deleting_a_remote_branch_passes(self):
        self.git("checkout", "-q", "-b", "side")
        self.commit("side.md", "A plain note.\n")
        self.assertEqual(self.git("push", "origin", "side").returncode, 0)
        result = self.git("push", "origin", "--delete", "side")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_waiver_still_scans_secrets_on_a_new_branch(self):
        self.git("checkout", "-q", "-b", "side")
        self.commit("config.md", f"token: {SECRET}\n")
        leaked = self.git("push", "origin", "side", extra={"PRIVACY_SCAN_WAIVE": "1"})
        self.assertNotEqual(leaked.returncode, 0)
        self.assertIn("leaks found", leaked.stdout + leaked.stderr)

    def test_a_secret_stops_the_push(self):
        self.commit("config.md", f"token: {SECRET}\n")
        result = self.push()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("secret", result.stdout + result.stderr)

    def test_an_annotated_tag_message_is_scanned(self):
        self.git("tag", "-a", "v1", "-m", f"release for {TERM}")
        result = self.git("push", "origin", "v1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("term #1", result.stdout + result.stderr)

    def test_a_new_branch_ignores_what_only_another_remote_holds(self):
        other = os.path.join(self.tmp, "other.git")
        self.git("init", "-q", "--bare", "-b", "main", other, cwd=self.tmp)
        self.git("remote", "add", "other", other)
        self.git("checkout", "-q", "-b", "side")
        self.commit("side.md", f"Met the {TERM} team today.\n")
        self.git("-c", "core.hooksPath=/dev/null", "push", "-q", "other", "side")
        self.git("fetch", "-q", "other")
        self.assertNotEqual(self.git("push", "origin", "side").returncode, 0)

    def test_a_branch_name_is_scanned(self):
        self.git("checkout", "-q", "-b", f"{TERM}-fix")
        self.commit("notes.md", "A plain note.\n")
        result = self.git("push", "origin", f"{TERM}-fix")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("term #1", result.stdout + result.stderr)

    def test_a_local_branch_name_that_stays_local_is_not_scanned(self):
        self.git("checkout", "-q", "-b", f"wip-{TERM}")
        self.commit("notes.md", "A plain note.\n")
        result = self.git("push", "origin", f"wip-{TERM}:refs/heads/feature")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_new_remote_gets_the_whole_history_despite_stale_tracking_refs(self):
        self.commit("old.md", f"Met the {TERM} team today.\n")
        self.git("-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
        fresh = os.path.join(self.tmp, "fresh.git")
        self.git("init", "-q", "--bare", "-b", "main", fresh, cwd=self.tmp)
        self.git("remote", "set-url", "origin", fresh)
        self.assertNotEqual(self.push().returncode, 0)

    def test_a_tag_inside_a_tag_is_scanned(self):
        self.git("tag", "-a", "inner", "-m", f"inner note for {TERM}")
        self.git("tag", "-a", "outer", "inner", "-m", "outer note")
        result = self.git("push", "origin", "outer")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("term #1", result.stdout + result.stderr)

    def test_pushing_a_blob_is_refused(self):
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.repo, env=self.env,
                              input="loose text\n", capture_output=True, text=True).stdout.strip()
        result = self.git("push", "origin", f"{blob}:refs/tags/loose")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a commit", result.stderr)

    def test_a_secret_added_while_resolving_a_merge_is_caught(self):
        self.commit("notes.md", "base\n")
        self.push()
        self.git("checkout", "-q", "-b", "side")
        self.commit("notes.md", "side version\n")
        self.git("checkout", "-q", "main")
        self.commit("notes.md", "main version\n")
        self.git("merge", "-q", "side")
        with open(os.path.join(self.repo, "notes.md"), "w") as handle:
            handle.write(f"token: {SECRET}\n")
        self.git("add", "notes.md")
        self.git("commit", "-q", "--no-edit")
        leaked = self.push(extra={"PRIVACY_SCAN_WAIVE": "1"})
        self.assertNotEqual(leaked.returncode, 0)
        self.assertIn("leaks found", leaked.stdout + leaked.stderr)

    def test_waiver_skips_terms_but_not_secrets(self):
        self.commit("notes.md", f"Met the {TERM} team today.\n")
        waived = self.push(extra={"PRIVACY_SCAN_WAIVE": "1"})
        self.assertEqual(waived.returncode, 0, waived.stderr)
        self.commit("config.md", f"token: {SECRET}\n")
        leaked = self.push(extra={"PRIVACY_SCAN_WAIVE": "1"})
        self.assertNotEqual(leaked.returncode, 0)
        self.assertIn("leaks found", leaked.stdout + leaked.stderr)


if __name__ == "__main__":
    unittest.main()
