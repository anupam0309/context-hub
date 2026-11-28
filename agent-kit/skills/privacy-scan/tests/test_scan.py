"""Behavior tests for scan.py against throwaway git repositories with a bare remote."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "scan.py"
spec = importlib.util.spec_from_file_location("scan", SCRIPT)
assert spec is not None and spec.loader is not None
scan = importlib.util.module_from_spec(spec)
sys.modules["scan"] = scan
spec.loader.exec_module(scan)

# Built at runtime so no test file contains a term it expects to be flagged.
TERM = "zz" + "acmeclient" + "zz"
SHORT = "q" + "xz"
PERSON_EMAIL = "person" + "@" + "clientcorp.io"


def git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Sample Author", "GIT_AUTHOR_EMAIL": "author@example.com",
           "GIT_COMMITTER_NAME": "Sample Author", "GIT_COMMITTER_EMAIL": "author@example.com"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout


class RepoCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.remote = base / "remote.git"
        git(base, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.repo = base / "work"
        git(base, "clone", "-q", str(self.remote), str(self.repo))
        git(self.repo, "checkout", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text("ignored.txt\n.identifier-denylist\n")
        (self.repo / "old.md").write_text(f"pushed earlier: {TERM}\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "initial")
        git(self.repo, "push", "-q", "-u", "origin", "main")
        self.terms = Path(tmp.name) / "terms.txt"
        self.terms.write_text(f"# private\n{TERM}\n{SHORT}\n")
        # The user's decisions file. Missing until a test writes it.
        config = base / "config"
        config.mkdir()
        self.user_terms = config / "terms.txt"
        patcher = mock.patch.object(scan, "USER_TERMS", self.user_terms)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_scan(self, *extra: str) -> tuple[int, dict]:
        from io import StringIO
        from contextlib import redirect_stdout, redirect_stderr
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = scan.main(["--repo", str(self.repo), "--terms", str(self.terms), "--no-gitleaks", "--json", *extra])
        return code, json.loads(out.getvalue())

    def findings(self, payload: dict) -> list[dict]:
        return [f for r in payload["results"] for f in r["findings"]]

    def test_pushed_content_is_not_reported_and_clean_exits_zero(self):
        code, payload = self.run_scan()
        self.assertEqual(code, 0)
        self.assertEqual(self.findings(payload), [])

    def test_added_line_is_reported_by_index_without_the_term(self):
        (self.repo / "new.md").write_text("line one\nmentions " + TERM.upper() + " here\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "add notes")
        code, payload = self.run_scan()
        self.assertEqual(code, 1)
        [finding] = self.findings(payload)
        self.assertEqual((finding["source"], finding["location"], finding["detail"]), ("diff", "new.md:2", "term #1"))
        self.assertNotIn(TERM.lower(), json.dumps(payload).lower())

    def test_finding_names_the_code_name_from_the_terms_file(self):
        self.user_terms.write_text(f"# decisions\n{TERM.upper()} = Bluefin\n")
        (self.repo / "new.md").write_text(f"mentions {TERM} and {SHORT}\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "add notes")
        _, payload = self.run_scan()
        details = sorted(f["detail"] for f in self.findings(payload))
        self.assertEqual(details, ["term #1, code name: Bluefin", "term #2"])
        self.assertNotIn(TERM.lower(), json.dumps(payload).lower())

    def test_unstaged_and_untracked_changes_count_but_ignored_files_do_not(self):
        (self.repo / "old.md").write_text(f"pushed earlier: {TERM}\nedited: {TERM}\n")
        (self.repo / "draft.md").write_text(TERM + "\n")
        (self.repo / "ignored.txt").write_text(TERM + "\n")
        _, payload = self.run_scan()
        sources = sorted((f["source"], f["location"]) for f in self.findings(payload))
        self.assertEqual(sources, [("diff", "old.md:2"), ("untracked", "draft.md:1")])

    def test_removed_lines_are_not_exposure(self):
        (self.repo / "old.md").write_text("nothing private now\n")
        _, payload = self.run_scan()
        self.assertEqual(self.findings(payload), [])

    def test_commit_message_and_new_author_email_are_scanned(self):
        (self.repo / "a.md").write_text("neutral\n")
        git(self.repo, "add", "-A")
        subprocess.run(["git", "commit", "-q", "-m", f"fix for {TERM}"], cwd=self.repo, check=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "X", "GIT_AUTHOR_EMAIL": PERSON_EMAIL,
                            "GIT_COMMITTER_NAME": "X", "GIT_COMMITTER_EMAIL": PERSON_EMAIL})
        _, payload = self.run_scan()
        commit = {f["category"]: f["detail"] for f in self.findings(payload) if f["source"] == "commit"}
        self.assertEqual(commit["term"], "term #1")
        self.assertEqual(commit["email"], "p***@c***.io")

    def test_pushed_author_email_and_safe_domains_are_allowed(self):
        (self.repo / "b.md").write_text("author@example.com, ops@sample.invalid, 1+bot@users.noreply.github.com\n")
        _, payload = self.run_scan()
        self.assertEqual(self.findings(payload), [])

    def test_short_terms_match_whole_words_only(self):
        (self.repo / "c.md").write_text(f"a{SHORT}b is a substring\n")
        _, payload = self.run_scan()
        self.assertEqual(self.findings(payload), [])
        (self.repo / "c.md").write_text(f"the {SHORT} team\n")
        _, payload = self.run_scan()
        self.assertEqual([f["detail"] for f in self.findings(payload)], ["term #2"])

    def test_patterns_flag_tenant_hosts_org_ids_and_home_paths(self):
        (self.repo / "d.md").write_text(
            "https://" + "bigco" + ".my.salesforce.com/x\n"
            "https://<my-domain>.my.salesforce.com/services/oauth2/token\n"
            "org 00D" + "5e000000AbCd" + "\n"
            "/Users/" + "jdoe" + "/repo and /Users/runner/work\n")
        _, payload = self.run_scan()
        found = sorted((f["location"], f["category"]) for f in self.findings(payload))
        self.assertEqual(found, [("d.md:1", "tenant-host"), ("d.md:3", "salesforce-org-id"), ("d.md:4", "home-path")])

    def test_private_ips_need_four_parts_so_version_numbers_pass(self):
        # A lockfile's engines range ("^10.6.0") once read as a private IP and stopped a push.
        (self.repo / "v.md").write_text(
            '"node": "^8.16.0 || ^10.6.0 || >=11.0.0"\n'
            "version 10.0.0 and 172.16.4 and 192.168.1\n"
            "host " + "10.0." + "0.12" + "\n"
            "host " + "192.168." + "1.20" + "\n"
            "host " + "172.16." + "4.2" + "\n")
        _, payload = self.run_scan()
        found = sorted((f["location"], f["category"]) for f in self.findings(payload))
        self.assertEqual(found, [("v.md:3", "private-ip"), ("v.md:4", "private-ip"), ("v.md:5", "private-ip")])

    def test_repo_denylist_file_is_merged(self):
        (self.repo / ".identifier-denylist").write_text("zz" + "repoonly" + "zz\n")
        (self.repo / "e.md").write_text("zz" + "repoonly" + "zz\n")
        code, payload = self.run_scan()
        self.assertEqual(code, 1)
        self.assertEqual(payload["terms"], 3)

    def test_paths_mode_scans_files_outside_git(self):
        notes = self.repo.parent / "release-notes.md"
        notes.write_text("Thanks to the " + TERM + " team\n")
        code, payload = self.run_scan("--path", str(notes))
        self.assertEqual(code, 1)
        self.assertEqual([f["source"] for f in self.findings(payload)], ["path"])

    def test_not_a_repository_is_a_usage_error(self):
        from io import StringIO
        from contextlib import redirect_stdout, redirect_stderr
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            code = scan.main(["--repo", str(self.repo.parent), "--no-gitleaks"])
        self.assertEqual(code, 2)

    # --range: what a pre-push hook sends, commit by commit, instead of the working tree.

    def commit_file(self, name: str, text: str, message: str = "change") -> None:
        (self.repo / name).write_text(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message)

    def test_range_catches_a_term_a_later_commit_removed(self):
        self.commit_file("new.md", f"mentions {TERM}\n", "add")
        self.commit_file("new.md", "nothing private\n", "remove")
        self.assertEqual(self.run_scan()[0], 0)
        code, payload = self.run_scan("--range", "origin/main..HEAD")
        self.assertEqual(code, 1)
        [finding] = self.findings(payload)
        self.assertEqual(finding["source"], "diff")
        self.assertTrue(finding["location"].startswith("new.md:1 @"), finding["location"])

    def test_range_scans_a_branch_that_is_not_checked_out(self):
        git(self.repo, "checkout", "-q", "-b", "side")
        self.commit_file("side.md", f"mentions {TERM}\n")
        git(self.repo, "checkout", "-q", "main")
        code, payload = self.run_scan("--range", "side --not --remotes")
        self.assertEqual(code, 1)
        self.assertEqual([f["location"].split(" ")[0] for f in self.findings(payload)], ["side.md:1"])

    def test_range_ignores_unstaged_and_untracked_changes(self):
        (self.repo / "draft.md").write_text(TERM + "\n")
        (self.repo / "old.md").write_text(f"pushed earlier: {TERM}\nedited: {TERM}\n")
        code, payload = self.run_scan("--range", "origin/main..HEAD")
        self.assertEqual((code, self.findings(payload)), (0, []))

    def test_range_scans_commit_messages_in_the_range(self):
        self.commit_file("a.md", "neutral\n", f"fix for {TERM}")
        _, payload = self.run_scan("--range", "origin/main..HEAD")
        self.assertEqual([f["source"] for f in self.findings(payload)], ["commit"])

    def test_an_unreadable_range_is_an_error_not_a_clean_scan(self):
        from io import StringIO
        from contextlib import redirect_stdout, redirect_stderr
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            code = scan.main(["--repo", str(self.repo), "--terms", str(self.terms), "--no-gitleaks",
                              "--range", "0123456789abcdef0123456789abcdef01234567..HEAD"])
        self.assertEqual(code, 2)

    def test_range_catches_a_term_added_while_resolving_a_merge(self):
        self.commit_file("notes.md", "base\n")
        git(self.repo, "push", "-q", "origin", "main")
        git(self.repo, "checkout", "-q", "-b", "side")
        self.commit_file("notes.md", "side version\n")
        git(self.repo, "checkout", "-q", "main")
        self.commit_file("notes.md", "main version\n")
        # The merge stops on the conflict; it still needs an identity, which a CI runner lacks.
        subprocess.run(["git", "-c", "user.name=Sample Author", "-c", "user.email=author@example.com",
                        "merge", "-q", "side"], cwd=self.repo, capture_output=True)
        self.assertTrue((self.repo / ".git" / "MERGE_HEAD").exists())
        (self.repo / "notes.md").write_text(f"resolved with {TERM}\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--no-edit")
        code, payload = self.run_scan("--range", "origin/main..HEAD")
        self.assertEqual(code, 1)
        self.assertEqual({f["location"].split(" ")[0] for f in self.findings(payload)}, {"notes.md:1"})

    def test_range_does_not_report_what_a_pull_merge_brought_in(self):
        other = self.repo.parent / "other"
        git(self.repo.parent, "clone", "-q", str(self.remote), str(other))
        (other / "theirs.md").write_text(f"already on the remote: {TERM}\n")
        git(other, "add", "-A")
        git(other, "commit", "-q", "-m", "theirs")
        git(other, "push", "-q", "origin", "main")
        self.commit_file("mine.md", "local work\n")
        git(self.repo, "fetch", "-q")
        git(self.repo, "merge", "-q", "--no-edit", "origin/main")
        code, payload = self.run_scan("--range", "origin/main..HEAD")
        self.assertEqual((code, self.findings(payload)), (0, []))

    def test_range_allows_only_emails_the_target_already_has(self):
        (self.repo / "a.md").write_text("neutral\n")
        git(self.repo, "add", "-A")
        subprocess.run(["git", "commit", "-q", "-m", "work"], cwd=self.repo, check=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "X", "GIT_AUTHOR_EMAIL": PERSON_EMAIL,
                            "GIT_COMMITTER_NAME": "X", "GIT_COMMITTER_EMAIL": PERSON_EMAIL})
        git(self.repo, "push", "-q", "origin", "main")
        pushed = git(self.repo, "rev-parse", "HEAD").strip()
        (self.repo / "b.md").write_text("more\n")
        git(self.repo, "add", "-A")
        subprocess.run(["git", "commit", "-q", "-m", "more work"], cwd=self.repo, check=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "X", "GIT_AUTHOR_EMAIL": PERSON_EMAIL,
                            "GIT_COMMITTER_NAME": "X", "GIT_COMMITTER_EMAIL": PERSON_EMAIL})
        # The email is already on origin, so a push bounded by origin's tip is not new exposure ...
        self.assertEqual(self.run_scan("--range", f"{pushed}..HEAD")[0], 0)
        self.assertEqual(self.run_scan("--range", f"HEAD --not {pushed}")[0], 0)
        # ... but a push of the whole history to an empty mirror is.
        code, payload = self.run_scan("--range", "HEAD")
        self.assertEqual(code, 1)
        self.assertIn("commit", [f["source"] for f in self.findings(payload)])

    def test_a_lone_carriage_return_does_not_hide_the_rest_of_a_line(self):
        self.commit_file("cr.md", f"ok\r{TERM}\n")
        code, _ = self.run_scan("--range", "origin/main..HEAD")
        self.assertEqual(code, 1)
        self.assertEqual(self.run_scan()[0], 1)

    def test_gitleaks_ranges_include_merge_diffs(self):
        calls = []

        def record(args, cwd, stdin=None):
            calls.append(args)
            return subprocess.CompletedProcess(args, 0, stdout="[]", stderr="")

        result = scan.RepoResult(repo=str(self.repo), base=None)
        with mock.patch.object(scan.shutil, "which", return_value="/usr/bin/gitleaks"), \
                mock.patch.object(scan, "run", side_effect=record):
            scan.gitleaks(self.repo, None, result, ["a..b"])
        self.assertIn("--log-opts=--diff-merges=first-parent a..b", calls[0])

    def test_range_reads_unusual_file_names_and_lines(self):
        self.commit_file("café notes.md", f"mentions {TERM}\n")
        self.commit_file("plus.md", f"++ looks like a header\nthen {TERM}\n")
        self.commit_file("feed.md", f"before\x0cafter {TERM}\n")
        _, payload = self.run_scan("--range", "origin/main..HEAD")
        files = sorted(f["location"].split(":")[0] for f in self.findings(payload))
        self.assertEqual(files, ["café notes.md", "feed.md", "plus.md"])

    def test_range_ignores_a_custom_diff_prefix(self):
        git(self.repo, "config", "diff.noprefix", "true")
        self.commit_file("new.md", f"mentions {TERM}\n")
        code, _ = self.run_scan("--range", "origin/main..HEAD")
        self.assertEqual(code, 1)

    def test_unreadable_gitleaks_output_is_a_finding(self):
        garbled = subprocess.CompletedProcess(["gitleaks"], 0, stdout="not json", stderr="")
        result = scan.RepoResult(repo=str(self.repo), base=None)
        with mock.patch.object(scan.shutil, "which", return_value="/usr/bin/gitleaks"), \
                mock.patch.object(scan, "run", return_value=garbled):
            scan.gitleaks(self.repo, None, result)
        self.assertEqual({f.category for f in result.findings}, {"secret-scan-failed"})

    def test_a_failing_gitleaks_is_a_finding_not_a_clean_scan(self):
        failed = subprocess.CompletedProcess(["gitleaks"], 1, stdout="", stderr="unknown command")
        result = scan.RepoResult(repo=str(self.repo), base=None)
        with mock.patch.object(scan.shutil, "which", return_value="/usr/bin/gitleaks"), \
                mock.patch.object(scan, "run", return_value=failed):
            scan.gitleaks(self.repo, None, result)
        self.assertTrue(result.findings)
        self.assertEqual(result.findings[0].category, "secret-scan-failed")

    # A private remote is not told anything new by a value it already holds.

    def run_private(self, *extra: str) -> tuple[int, dict]:
        with mock.patch.object(scan, "remote_is_private", return_value=True):
            return self.run_scan(*extra)

    def notes(self, payload: dict) -> str:
        return " ".join(n for r in payload["results"] for n in r["notes"])

    def test_private_remote_skips_a_term_it_already_holds_and_says_so(self):
        (self.repo / "new.md").write_text("mentions " + TERM.upper() + " here\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", f"more on {TERM}")
        code, payload = self.run_private()
        self.assertEqual(code, 0)
        self.assertEqual(self.findings(payload), [])
        self.assertIn("term #1", self.notes(payload))
        self.assertNotIn(TERM.lower(), json.dumps(payload).lower())

    def test_private_remote_still_reports_a_term_it_does_not_hold(self):
        (self.repo / "new.md").write_text(f"the {SHORT} team and {TERM}\n")
        code, payload = self.run_private()
        self.assertEqual(code, 1)
        self.assertEqual([f["detail"] for f in self.findings(payload)], ["term #2"])

    def test_private_remote_skips_an_identity_already_in_its_history(self):
        with self.terms.open("a") as handle:
            handle.write("Sample Author\n")
        (self.repo / "new.md").write_text("neutral\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "neutral")
        code, payload = self.run_private()
        self.assertEqual((code, self.findings(payload)), (0, []))
        code, payload = self.run_scan()
        self.assertEqual(code, 1)
        self.assertEqual({f["source"] for f in self.findings(payload)}, {"commit"})

    def test_private_remote_still_reports_a_new_author(self):
        (self.repo / "new.md").write_text("neutral\n")
        git(self.repo, "add", "-A")
        subprocess.run(["git", "commit", "-q", "-m", "neutral"], cwd=self.repo, check=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "X", "GIT_AUTHOR_EMAIL": PERSON_EMAIL,
                            "GIT_COMMITTER_NAME": "X", "GIT_COMMITTER_EMAIL": PERSON_EMAIL})
        code, payload = self.run_private()
        self.assertEqual(code, 1)
        self.assertEqual({f["category"] for f in self.findings(payload)}, {"email"})

    def test_private_remote_skips_only_the_pattern_values_it_holds(self):
        held, fresh = "00D" + "5e000000AbCd", "00D" + "5e000000WxYz"
        (self.repo / "org.md").write_text(f"org {held}\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "org")
        git(self.repo, "push", "-q", "origin", "main")
        (self.repo / "org.md").write_text(f"org {held}\nagain {held}\nother {fresh}\n")
        code, payload = self.run_private()
        self.assertEqual(code, 1)
        self.assertEqual([f["location"] for f in self.findings(payload)], ["org.md:3"])

    def test_every_remote_must_be_private(self):
        git(self.repo, "remote", "add", "mirror", "https://example.invalid/sample/repo.git")
        (self.repo / "new.md").write_text(TERM + "\n")
        with mock.patch.object(scan, "remote_is_private", side_effect=lambda url: "example.invalid" not in url):
            code, payload = self.run_scan()
        self.assertEqual(code, 1)
        self.assertEqual([f["detail"] for f in self.findings(payload)], ["term #1"])

    def test_a_separate_push_url_decides_not_the_fetch_url(self):
        git(self.repo, "remote", "set-url", "--push", "origin", "https://example.invalid/sample/public.git")
        (self.repo / "new.md").write_text(TERM + "\n")
        with mock.patch.object(scan, "remote_is_private", side_effect=lambda url: "example.invalid" not in url):
            code, _ = self.run_scan()
        self.assertEqual(code, 1)

    def test_a_base_the_remote_does_not_have_gets_the_full_scan(self):
        (self.repo / "local.md").write_text(f"the {SHORT} team\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "not pushed")
        (self.repo / "new.md").write_text(f"the {SHORT} team again\n")
        code, payload = self.run_private("--base", "HEAD")
        self.assertEqual(code, 1)
        self.assertEqual([f["location"] for f in self.findings(payload)], ["new.md:1"])

    def bare_remote(self, name: str) -> Path:
        path = self.repo.parent / name
        git(self.repo.parent, "init", "-q", "--bare", "-b", "main", str(path))
        return path

    def test_a_second_private_remote_without_the_base_gets_the_full_scan(self):
        git(self.repo, "remote", "add", "other", str(self.bare_remote("other.git")))
        (self.repo / "new.md").write_text(TERM + "\n")
        code, payload = self.run_private()
        self.assertEqual(code, 1)
        self.assertEqual([f["detail"] for f in self.findings(payload)], ["term #1"])

    def test_a_repointed_remote_is_judged_as_it_is_now_not_by_local_refs(self):
        git(self.repo, "remote", "set-url", "origin", str(self.bare_remote("other.git")))
        (self.repo / "new.md").write_text(TERM + "\n")
        code, _ = self.run_private()
        self.assertEqual(code, 1)

    def test_a_separate_push_url_must_have_the_base(self):
        git(self.repo, "remote", "set-url", "--push", "origin", str(self.bare_remote("other.git")))
        (self.repo / "new.md").write_text(TERM + "\n")
        code, _ = self.run_private()
        self.assertEqual(code, 1)

    def test_every_push_url_of_a_remote_counts(self):
        git(self.repo, "remote", "set-url", "--add", "--push", "origin", str(self.remote))
        git(self.repo, "remote", "set-url", "--add", "--push", "origin", str(self.bare_remote("other.git")))
        (self.repo / "new.md").write_text(TERM + "\n")
        code, _ = self.run_private()
        self.assertEqual(code, 1)

    def test_a_value_scrubbed_from_the_remote_is_not_held_by_a_stale_ref(self):
        other = self.repo.parent / "other-clone"
        git(self.repo.parent, "clone", "-q", str(self.remote), str(other))
        (other / "old.md").write_text("nothing private now\n")
        git(other, "add", "-A")
        git(other, "commit", "-q", "--amend", "-m", "scrubbed")
        git(other, "push", "-q", "--force", "origin", "main")
        (self.repo / "new.md").write_text(TERM + "\n")
        code, payload = self.run_private()
        self.assertEqual(code, 1)
        self.assertIn("term #1", [f["detail"] for f in self.findings(payload)])

    def test_a_remote_that_cannot_be_read_gets_the_full_scan(self):
        git(self.repo, "remote", "set-url", "origin", str(self.repo.parent / "missing.git"))
        (self.repo / "new.md").write_text(TERM + "\n")
        self.assertEqual(self.run_private()[0], 1)

    # `<term> = allow:<repo>` lets a repository own a term, short ones included, on a private remote only.

    def test_allowed_short_term_is_skipped_on_its_private_remote(self):
        self.user_terms.write_text(f"# decisions\n{TERM}\n{SHORT.upper()} = allow:{self.remote}\n")
        (self.repo / "new.md").write_text(f"the {SHORT} team\n")
        code, payload = self.run_private()
        self.assertEqual((code, self.findings(payload)), (0, []))
        self.assertIn("term #2", self.notes(payload))

    def test_allowed_term_still_stops_a_push_when_the_remote_is_not_private(self):
        self.user_terms.write_text(f"{TERM}\n{SHORT} = allow:{self.remote}\n")
        (self.repo / "new.md").write_text(f"the {SHORT} team\n")
        code, payload = self.run_scan()
        self.assertEqual(code, 1)
        self.assertEqual([f["detail"] for f in self.findings(payload)], ["term #2"])

    def test_owned_only_skips_a_repo_owned_term_but_reports_one_merely_held(self):
        self.user_terms.write_text(f"{TERM}\n{SHORT} = allow:{self.remote}\n")
        notes = self.repo.parent / "tree.md"
        notes.write_text(f"the {SHORT} team and {TERM}\n")  # TERM is already on the remote, in old.md
        code, payload = self.run_private("--remote-path", str(notes), "--owned-only")
        self.assertEqual(code, 1)
        self.assertEqual([f["detail"] for f in self.findings(payload)], ["term #1"])
        self.assertIn("term #2", self.notes(payload))

    def test_a_term_allowed_for_another_repo_still_stops_this_one(self):
        self.user_terms.write_text(f"{SHORT} = allow:sample/other-repo\n")
        (self.repo / "new.md").write_text(f"the {SHORT} team\n")
        code, _ = self.run_private()
        self.assertEqual(code, 1)

    def test_a_repo_allow_line_alone_flags_the_term_everywhere_else(self):
        self.terms.write_text(f"{SHORT}\n")
        self.user_terms.write_text(f"{TERM} = allow:sample/other-repo\n")
        (self.repo / "new.md").write_text(f"mentions {TERM}\n")
        code, payload = self.run_scan()
        self.assertEqual(code, 1)
        self.assertEqual([f["detail"] for f in self.findings(payload)], ["term #1"])

    def test_remote_key_matches_ssh_and_https_forms_of_one_repo(self):
        self.assertEqual(scan.remote_key("git@github.com:Owner/Repo.git"), "owner/repo")
        self.assertEqual(scan.remote_key("https://github.com/owner/repo"), "owner/repo")
        self.assertEqual(scan.remote_key("Owner/Repo"), "owner/repo")

    # The one terms file: flagged, code-named, allowed and repo-owned terms.

    def test_an_allowed_term_is_not_flagged_but_a_task_file_still_flags_it(self):
        self.user_terms.write_text(f"{TERM} = allow\n")
        (self.repo / "new.md").write_text(f"mentions {TERM}\n")
        code, _ = self.run_scan()  # the task file self.terms lists TERM, which wins over the allow
        self.assertEqual(code, 1)
        self.terms.write_text(f"{SHORT}\n")
        code, payload = self.run_scan()
        self.assertEqual((code, self.findings(payload)), (0, []))

    def test_decision_lines_parse_and_odd_lines_stay_whole_terms(self):
        self.assertEqual(scan.parse_decision("Ube Ibakug = Heron"), ("Ube Ibakug", "Heron"))
        self.assertEqual(scan.parse_decision("Ube Ibakug = allow"), ("Ube Ibakug", "allow"))
        self.assertEqual(scan.parse_decision("Big = allow:Owner/Repo"), ("Big", "allow:Owner/Repo"))
        for whole in ("a=b", "key = two words", "x = allow:", " = Heron", "url?a = b c", "tenant = acme"):
            self.assertEqual(scan.parse_decision(whole), (whole, ""), whole)

    def test_a_term_both_allowed_and_flagged_stays_flagged_and_warns_by_line(self):
        for flagged_line in (f"{TERM} = Heron", TERM.upper()):
            self.user_terms.write_text(f"# header\n{TERM} = allow\n{flagged_line}\n")
            self.check_conflict_warning()

    def check_conflict_warning(self):
        from io import StringIO
        from contextlib import redirect_stdout, redirect_stderr
        out, err = StringIO(), StringIO()
        (self.repo / "new.md").write_text(f"mentions {TERM}\n")
        with redirect_stdout(out), redirect_stderr(err):
            code = scan.main(["--repo", str(self.repo), "--no-gitleaks", "--json"])
        self.assertEqual(code, 1)
        self.assertIn("lines 2, 3", err.getvalue())
        self.assertNotIn(TERM.lower(), (out.getvalue() + err.getvalue()).lower())

    def test_an_old_aliases_or_allow_file_stops_the_scan_until_merged(self):
        for name in ("aliases.txt", "allow.txt"):
            legacy = self.user_terms.parent / name
            legacy.write_text("x\n")
            from io import StringIO
            from contextlib import redirect_stdout, redirect_stderr
            err = StringIO()
            with redirect_stdout(StringIO()), redirect_stderr(err):
                code = scan.main(["--repo", str(self.repo), "--no-gitleaks"])
            self.assertEqual(code, 2)
            self.assertIn("privacy.py migrate", err.getvalue())
            legacy.unlink()

    # A file name reaches the remote too.

    def test_a_file_named_with_a_term_is_flagged_and_its_location_redacted(self):
        (self.repo / "notes").mkdir()
        (self.repo / "notes" / f"{TERM}.md").write_text("neutral\n")
        code, payload = self.run_scan()
        self.assertEqual(code, 1)
        sources = {(f["source"], f["location"]) for f in self.findings(payload)}
        self.assertIn(("filename", "notes/[term #1].md (file name)"), sources)
        self.assertNotIn(TERM.lower(), json.dumps(payload).lower())

    def test_a_secret_finding_hides_a_term_in_its_file_path(self):
        def fake_gitleaks(root, base, result, ranges=None):
            result.findings.append(scan.Finding(str(root), "gitleaks", f"config/{TERM}-prod.env:1", "secret", "token"))
        (self.repo / "plain.md").write_text("neutral\n")
        with mock.patch.object(scan, "gitleaks", fake_gitleaks):
            out = StringIO()
            with redirect_stdout(out), redirect_stderr(StringIO()):
                scan.main(["--repo", str(self.repo), "--terms", str(self.terms), "--json"])
        payload = json.loads(out.getvalue())
        self.assertEqual([f["location"] for f in self.findings(payload)], ["config/[term #1]-prod.env:1"])

    def test_output_shows_home_as_a_tilde_and_hides_terms_in_paths(self):
        notes = self.repo.parent / f"{TERM}-notes.txt"
        notes.write_text(f"{TERM}\n")
        with mock.patch.dict(os.environ, {"HOME": str(self.repo.parent)}):
            out = StringIO()
            with redirect_stdout(out), redirect_stderr(StringIO()):
                scan.main(["--repo", str(self.repo), "--terms", str(self.terms), "--path", str(notes),
                           "--no-gitleaks", "--json"])
        payload = json.loads(out.getvalue())
        self.assertEqual([r["repo"] for r in payload["results"]], ["~/work", "(paths)"])
        self.assertEqual([f["location"] for f in self.findings(payload)], ["~/[term #1]-notes.txt:1"])

    def test_range_flags_a_file_renamed_to_a_term(self):
        git(self.repo, "mv", "old.md", f"{TERM}-notes.md")
        git(self.repo, "commit", "-q", "-m", "rename")
        code, payload = self.run_scan("--range", "origin/main..HEAD")
        self.assertEqual(code, 1)
        self.assertEqual({f["source"] for f in self.findings(payload)}, {"filename"})

    def test_no_push_urls_means_no_holdings(self):
        with mock.patch.object(scan, "push_urls", return_value=[]):
            self.assertIsNone(scan.holdings_for(self.repo, "HEAD", [TERM], False))

    def test_a_credential_in_the_url_never_reaches_a_command(self):
        with mock.patch("subprocess.run") as ran:
            self.assertFalse(scan.remote_has_commit(self.repo, "https://user:token@" + "github.com/o/r.git", "HEAD"))
        ran.assert_not_called()

    def test_terms_never_reach_a_command_line(self):
        (self.repo / "new.md").write_text(TERM + "\n")
        real = subprocess.run
        seen: list[list[str]] = []

        def spy(args, **kwargs):
            seen.append(list(args))
            return real(args, **kwargs)

        with mock.patch("subprocess.run", side_effect=spy):
            self.run_private()
        self.assertTrue(any("grep" in args for args in seen))
        self.assertFalse([args for args in seen if any(TERM.lower() in str(a).lower() for a in args)])

    def test_a_held_term_must_be_the_same_case_and_a_whole_word(self):
        word = "Zz" + "Helix" + "Client"
        self.terms.write_text(word + "\n")
        for pushed in ("x" + word + "x", word.lower()):
            with self.subTest(pushed=pushed):
                (self.repo / "old.md").write_text(pushed + "\n")
                git(self.repo, "add", "old.md")
                git(self.repo, "commit", "-q", "-m", "neutral")
                git(self.repo, "push", "-q", "origin", "main")
                (self.repo / "new.md").write_text(word + "\n")
                code, payload = self.run_private()
                self.assertEqual(code, 1)
                self.assertEqual({f["source"] for f in self.findings(payload)}, {"untracked"})

    def test_a_term_inside_a_binary_file_is_not_held(self):
        self.terms.write_text("zz" + "binaryonly" + "zz\n")
        (self.repo / "blob.bin").write_bytes(b"\0\0" + ("zz" + "binaryonly" + "zz").encode() + b"\0\0")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "neutral")
        git(self.repo, "push", "-q", "origin", "main")
        (self.repo / "new.md").write_text("zz" + "binaryonly" + "zz\n")
        self.assertEqual(self.run_private()[0], 1)

    def test_a_short_term_is_never_treated_as_held(self):
        (self.repo / "old.md").write_text(f"the {SHORT} team\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "neutral")
        git(self.repo, "push", "-q", "origin", "main")
        (self.repo / "new.md").write_text(f"the {SHORT} team again\n")
        code, payload = self.run_private()
        self.assertEqual(code, 1)
        self.assertEqual([f["detail"] for f in self.findings(payload)], ["term #2"])

    def test_an_exact_pushed_identity_is_known_even_with_a_short_term_in_it(self):
        self.terms.write_text("co" + "m\n")
        (self.repo / "new.md").write_text("neutral\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "neutral")
        code, payload = self.run_private()
        self.assertEqual((code, self.findings(payload)), (0, []))
        self.assertIn("commit identity " + scan.mask("Sample Author <author@example.com>"), self.notes(payload))
        self.assertNotIn("author@example.com", self.notes(payload))

    def test_a_new_identity_or_a_message_with_a_short_term_is_still_reported(self):
        self.terms.write_text("co" + "m\n")
        (self.repo / "new.md").write_text("neutral\n")
        git(self.repo, "add", "-A")
        subprocess.run(["git", "commit", "-q", "-m", "neutral"], cwd=self.repo, check=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "Other Name", "GIT_AUTHOR_EMAIL": "author@example.com",
                            "GIT_COMMITTER_NAME": "Sample Author", "GIT_COMMITTER_EMAIL": "author@example.com"})
        code, payload = self.run_private()
        self.assertEqual(code, 1)
        self.assertEqual([f["source"] for f in self.findings(payload)], ["commit"])
        git(self.repo, "commit", "-q", "--amend", "--reset-author", "-m", "about " + "co" + "m")
        code, payload = self.run_private()
        self.assertEqual(code, 1)
        self.assertEqual([f["source"] for f in self.findings(payload)], ["commit"])

    def test_a_pattern_value_inside_a_longer_held_value_is_not_held(self):
        cases = [("jo" + PERSON_EMAIL, PERSON_EMAIL, "email"),
                 ("10." + "0.0." + "12", "10." + "0.0." + "1", "private-ip"),
                 ("not" + "bigco.my." + "salesforce.com", "bigco.my." + "salesforce.com", "tenant-host")]
        for held, fresh, category in cases:
            with self.subTest(category=category):
                (self.repo / "values.md").write_text(f"value {held}\n")
                git(self.repo, "add", "-A")
                git(self.repo, "commit", "-q", "-m", "neutral")
                git(self.repo, "push", "-q", "origin", "main")
                (self.repo / "fresh.md").write_text(f"new {fresh}\n")
                code, payload = self.run_private()
                self.assertEqual(code, 1)
                self.assertEqual([f["category"] for f in self.findings(payload)], [category])

    def test_an_org_id_differing_only_in_case_is_a_different_org(self):
        held, fresh = "00D" + "5e000000AbCd", "00D" + "5E000000ABCD"
        (self.repo / "org.md").write_text(f"org {held}\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "org")
        git(self.repo, "push", "-q", "origin", "main")
        (self.repo / "new.md").write_text(f"other {fresh}\n")
        code, payload = self.run_private()
        self.assertEqual(code, 1)
        self.assertEqual([f["category"] for f in self.findings(payload)], ["salesforce-org-id"])

    def test_the_note_names_skipped_pattern_values_by_category_and_mask(self):
        held = "00D" + "5e000000AbCd"
        (self.repo / "org.md").write_text(f"org {held}\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "org")
        git(self.repo, "push", "-q", "origin", "main")
        (self.repo / "new.md").write_text(f"again {held}\n")
        code, payload = self.run_private()
        self.assertEqual(code, 0)
        self.assertIn("salesforce-org-id " + scan.mask(held), self.notes(payload))
        self.assertNotIn(held, json.dumps(payload))

    def test_a_secret_finding_survives_a_private_remote(self):
        def plant(root, base, result, ranges=None):
            result.findings.append(scan.Finding(str(root), "gitleaks", "new.md:1", "secret", "generic-api-key"))

        with mock.patch.object(scan, "gitleaks", side_effect=plant):
            from io import StringIO
            from contextlib import redirect_stdout, redirect_stderr
            out = StringIO()
            with mock.patch.object(scan, "remote_is_private", return_value=True), redirect_stdout(out), redirect_stderr(StringIO()):
                code = scan.main(["--repo", str(self.repo), "--terms", str(self.terms), "--json"])
        self.assertEqual(code, 1)
        self.assertIn("generic-api-key", out.getvalue())

    def test_no_remote_gets_the_full_scan(self):
        git(self.repo, "remote", "remove", "origin")
        code, payload = self.run_private()
        self.assertEqual(code, 1)
        self.assertIn("term #1", [f["detail"] for f in self.findings(payload)])

    def test_strict_reports_what_a_private_remote_holds(self):
        (self.repo / "new.md").write_text(TERM + "\n")
        code, payload = self.run_private("--strict")
        self.assertEqual(code, 1)
        self.assertEqual([f["detail"] for f in self.findings(payload)], ["term #1"])

    def test_path_stays_strict_and_remote_path_uses_what_the_remote_holds(self):
        body = self.repo.parent / "pr-body.md"
        body.write_text("About the " + TERM + " team\n")
        self.assertEqual(self.run_private("--path", str(body))[0], 1)
        self.assertEqual(self.run_private("--remote-path", str(body))[0], 0)
        self.assertEqual(self.run_private("--remote-path", str(body), "--strict")[0], 1)
        body.write_text(f"About the {SHORT} team\n")
        code, payload = self.run_private("--remote-path", str(body))
        self.assertEqual(code, 1)
        self.assertEqual([f["source"] for f in self.findings(payload)], ["path"])

    def test_remote_path_stays_strict_when_the_remote_is_not_private(self):
        body = self.repo.parent / "pr-body.md"
        body.write_text("About the " + TERM + " team\n")
        self.assertEqual(self.run_scan("--remote-path", str(body))[0], 1)

    def test_remote_path_needs_one_repo(self):
        from io import StringIO
        from contextlib import redirect_stdout, redirect_stderr
        body = self.repo.parent / "pr-body.md"
        body.write_text("neutral\n")
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            code = scan.main(["--repo", str(self.repo), "--repo", str(self.repo), "--remote-path", str(body),
                              "--no-gitleaks"])
        self.assertEqual(code, 2)


class RemoteVisibilityCase(unittest.TestCase):
    def test_web_address_drops_credentials_and_ignores_local_paths(self):
        cases = {
            "https://github.com/sample/repo.git": "https://github.com/sample/repo",
            "https://user:token@" + "github.com/sample/repo.git": "https://github.com/sample/repo",
            "http://github.com/sample/repo/": "https://github.com/sample/repo",
            "git@github.com:sample/repo.git": "https://github.com/sample/repo",
            "ssh://git@github.com:22/sample/repo.git": "https://github.com/sample/repo",
            "git@GitHub.com:sample/repo": "https://github.com/sample/repo",
            "/tmp/remote.git": None,
            "../remote.git": None,
            "file:///tmp/remote.git": None,
            "https://git.corp.invalid:8443/sample/repo.git": None,
            "https://github.com:8443/sample/repo.git": None,
            "https://gitlab.invalid/sample/repo.git": None,
            "git@github-work:sample/repo.git": None,
            "https://github.com/sample/repo/subpath": None,
            "https://github.com/sample": None,
            "https://github.com/sample/repo.wiki.git": None,
            "git@github.com:sample/repo.wiki.git": None,
        }
        for remote, expected in cases.items():
            self.assertEqual(scan.web_address(remote), expected, remote)

    def http_error(self, code: int) -> urllib.error.HTTPError:
        error = urllib.error.HTTPError("https://github.com/sample/repo", code, "x", {}, None)  # type: ignore[arg-type]
        self.addCleanup(error.close)
        return error

    def test_only_a_404_to_an_anonymous_request_counts_as_private(self):
        with mock.patch("urllib.request.build_opener") as build:
            build.return_value.open.side_effect = self.http_error(404)
            self.assertTrue(scan.remote_is_private("https://user:token@" + "github.com/sample/repo.git"))
        request = build.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://github.com/sample/repo")
        self.assertIsNone(request.get_header("Authorization"))
        for failure in (self.http_error(301), self.http_error(302), self.http_error(403), self.http_error(429),
                        self.http_error(500), urllib.error.URLError("offline"), TimeoutError()):
            with mock.patch("urllib.request.build_opener") as build:
                build.return_value.open.side_effect = failure
                self.assertFalse(scan.remote_is_private("https://github.com/sample/repo.git"), repr(failure))
        with mock.patch("urllib.request.build_opener"):
            self.assertFalse(scan.remote_is_private("https://github.com/sample/repo.git"))

    def test_the_check_ignores_proxies_and_does_not_follow_redirects(self):
        with mock.patch("urllib.request.build_opener") as build:
            build.return_value.open.side_effect = self.http_error(404)
            scan.remote_is_private("https://github.com/sample/repo.git")
        handlers = build.call_args.args
        proxy = next(h for h in handlers if isinstance(h, urllib.request.ProxyHandler))
        self.assertEqual(proxy.proxies, {})
        redirect = next(h for h in handlers if isinstance(h, urllib.request.HTTPRedirectHandler))
        self.assertIsNone(redirect.redirect_request(None, None, 302, "Found", {}, "https://example.invalid/login"))

    def test_a_remote_outside_the_checked_hosts_never_touches_the_network(self):
        for remote in ("/tmp/remote.git", "https://git.corp.invalid/sample/repo.git"):
            with mock.patch("urllib.request.build_opener") as build:
                self.assertFalse(scan.remote_is_private(remote))
            build.assert_not_called()


if __name__ == "__main__":
    unittest.main()
