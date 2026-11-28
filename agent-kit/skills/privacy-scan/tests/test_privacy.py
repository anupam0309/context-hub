"""Behavior tests for privacy.py: the model review, pending candidates, decisions and migration.

A fake `claude` (fake_claude.py) stands in for the model, so no test makes a network call.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
spec = importlib.util.spec_from_file_location("privacy", SCRIPTS / "privacy.py")
assert spec is not None and spec.loader is not None
privacy = importlib.util.module_from_spec(spec)
sys.modules["privacy"] = privacy
spec.loader.exec_module(privacy)
scan = privacy.scan
FAKE = Path(__file__).resolve().parent / "fake_claude.py"

# Built at runtime so this file holds no name a reviewer would stop on.
PERSON = "Qe" + "lvin " + "Dra" + "xmoor"
OTHER = "Ku" + "kukok " + "Sot" + "bavef"
PARTNER = "Fekov" + "nodev " + "Ati" + "kusoru"


def git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Tester", "GIT_AUTHOR_EMAIL": "author@example.com",
           "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": "author@example.com"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout


class PrivacyCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.remote = base / "remote.git"
        git(base, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.repo = base / "work"
        git(base, "clone", "-q", str(self.remote), str(self.repo))
        git(self.repo, "checkout", "-q", "-b", "main")
        (self.repo / "old.md").write_text("pushed earlier\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "initial")
        git(self.repo, "push", "-q", "-u", "origin", "main")
        config = base / "config"
        config.mkdir()
        self.terms = config / "terms.txt"
        patcher = mock.patch.object(scan, "USER_TERMS", self.terms)
        patcher.start()
        self.addCleanup(patcher.stop)
        bin_dir = base / "bin"
        bin_dir.mkdir()
        if os.name == "nt":  # Windows finds commands by extension, so the stand-in is a .cmd shim
            (bin_dir / "claude.cmd").write_text(f'@"{sys.executable}" "{FAKE}" %*\r\n')
        else:
            fake = bin_dir / "claude"
            fake.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
            fake.chmod(0o755)
        self.log = base / "calls.jsonl"
        env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_CLAUDE_LOG": str(self.log),
               "FAKE_CANARY_LAST": " ".join(privacy.CANARY_LAST), "FAKE_CLAUDE_MODE": "ok"}
        env_patch = mock.patch.dict(os.environ, env)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        sleep_patch = mock.patch.object(privacy.time, "sleep")
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = privacy.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def review(self, *extra: str) -> tuple[int, str, str]:
        return self.run_cli("review", "--repo", str(self.repo), *extra)

    def add(self, name: str, text: str, message: str = "add notes") -> None:
        (self.repo / name).write_text(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message)

    def calls(self) -> list[dict]:
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def pending(self) -> list[dict]:
        return privacy.load_pending(self.repo)["candidates"]

    # Review

    def test_a_new_name_becomes_a_pending_candidate_named_by_id_only(self):
        self.add("notes.md", f"met {PERSON} about the rollout.\n")
        code, out, err = self.review()
        self.assertEqual(code, 1)
        self.assertIn("candidate p1", out)
        self.assertNotIn(PERSON.lower(), (out + err).lower())
        self.assertEqual([c["term"] for c in self.pending()], [PERSON])
        code, out, _ = self.run_cli("pending", "--repo", str(self.repo))
        self.assertIn(PERSON, out)

    def test_clean_text_exits_zero(self):
        self.add("notes.md", "nothing private here\n")
        code, out, _ = self.review()
        self.assertEqual(code, 0)
        self.assertIn("clean", out)

    def test_the_call_has_no_tools_no_user_settings_and_an_empty_folder(self):
        self.add("notes.md", "plain text\n")
        self.review()
        [call] = self.calls()
        argv = call["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "project")
        self.assertEqual(argv[argv.index("--model") + 1], privacy.MODEL)
        self.assertIn("--strict-mcp-config", argv)
        self.assertEqual(call["files"], [])

    def test_a_name_not_found_as_written_still_stops_and_waits_for_the_user(self):
        self.add("notes.md", "plain text\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"extra:{OTHER}"}):
            code, out, _ = self.review()
        self.assertEqual(code, 1)
        [candidate] = self.pending()
        self.assertTrue(candidate["unlocated"])
        self.assertIn("not found as written", out)
        self.assertNotIn(OTHER.lower(), out.lower())
        self.assertEqual(self.review()[0], 1)  # kept even when the model does not name it again

    def test_part_of_the_canary_is_not_a_candidate(self):
        def answer(system, user):
            canary = next(re.search(rf"\b(\w+) {last}\b", user) for last in privacy.CANARY_LAST if last in user)
            return [{"term": canary.group(0)}, {"term": canary.group(1)}], 0.0
        with mock.patch.object(privacy, "call_model", side_effect=answer):
            review = privacy.review_items([("a.md:1", "plain text")], use_cache=False, decided=privacy.Decided())
        self.assertEqual(review.candidates, [])

    def test_names_are_found_in_joined_wrapped_and_encoded_forms(self):
        first, last = PERSON.split()
        for items in ([("a.md:1", f"see {first}{last} today")], [("a.md:1", f"reviewed by {first}"), ("a.md:2", f"{last} on Friday")],
                      [("a.md:1", f"q={first}%20{last}")], [("a.md:1", f"name: {first}+{last}")]):
            self.assertEqual(privacy.locate(PERSON, items, privacy.Decided()), ["a.md:1"], items)
        self.assertEqual(privacy.locate(PERSON, [("a.md:1", f"{first}"), ("b.md:1", f"{last}")], privacy.Decided()), [])

    def test_a_flagged_term_the_code_cannot_find_still_stops_but_an_allowed_one_passes(self):
        lookalike = PERSON.replace("e", "е", 1)  # a Cyrillic letter the fixed scan cannot match
        self.add("notes.md", f"met {lookalike}\n")
        self.terms.write_text(f"{PERSON}\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"extra:{PERSON}"}):
            self.assertEqual(self.review("--no-cache")[0], 1)
            self.assertTrue(self.pending()[-1]["unlocated"])
            privacy.save_pending(self.repo, {"repo": "", "repoKey": None, "next": 1, "candidates": []})
            self.terms.write_text(f"{PERSON} = allow\n")
            self.assertEqual(self.review("--no-cache")[0], 0)

    def test_a_name_wrapped_over_two_lines_is_found_and_reviewed_again(self):
        first, last = PERSON.split()
        self.add("notes.md", f"reviewed by {first}\n{last} on Friday\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"extra:{PERSON}"}):
            self.assertEqual(self.review()[0], 1)
            self.review()
        self.assertEqual(self.pending()[0]["locations"], ["notes.md:1"])
        self.assertEqual(len(self.calls()), 2)

    def test_a_short_term_is_never_found_inside_a_longer_word(self):
        self.assertEqual(privacy.locate("Al", [("a.md:1", "a local build, signed A.L.")], privacy.Decided()), [])
        self.assertEqual(privacy.locate("Al", [("a.md:1", "thanks Al")], privacy.Decided()), ["a.md:1"])
        self.assertEqual(privacy.safe_location("notes.json:3", ["js"], []), "notes.json:3")

    def test_an_allowed_term_covers_any_form_and_locations_compare_in_one_normal_form(self):
        allowed = privacy.Decided(passable_words=["Krauß"])
        self.assertEqual(privacy.locate("Krauss", [("a.md:1", "see KRAUSS here")], allowed), [])
        self.assertEqual(privacy.safe_location("Krauß-notes.md:1", ["Krauss"], []),
                         "<location hidden: it holds a term>")
        self.assertEqual(privacy.safe_location("Big%20Firm.md:1", ["Big Firm"], []),
                         "<location hidden: it holds a term>")

    def test_a_flagged_term_covers_only_where_the_fixed_scan_saw_it_as_written(self):
        flagged = "Nekimeloro Bank"
        self.terms.write_text(f"{flagged}\nKrauß\nPell & Ruddock\n")
        decided = privacy.decided_for(None, None, False)
        for line in ("q=Nekimeloro%20Bank", "NEKIMELORO BANK".replace(" ", "_"), "Pell &amp; Ruddock", "KRAUSS"):
            term = "Krauss" if "KRAUSS" in line else "Pell & Ruddock" if "Pell" in line else flagged
            self.assertEqual(privacy.locate(term, [("a.md:1", line)], decided), ["a.md:1"], line)
        self.assertEqual(privacy.locate(flagged, [("a.md:1", f"see {flagged} here")], decided), [])

    def test_an_allowed_name_never_covers_a_neighbour_across_punctuation(self):
        first, last = "Ma" + "rk", "Le" + "e"  # built at runtime, like the other names here
        allowed = privacy.Decided(passable_words=[f"{first} {last}"])
        for line in (f"Thanks {first}, {last} will send the contract", f"Thanks {first} - {last} will send it",
                     f"the re{first.lower()} {last} made"):
            self.assertEqual(privacy.locate(last, [("a.md:1", line)], allowed), ["a.md:1"], line)
        for line in (f"thanks {first}  {last}", f"see {first.lower()}_{last.lower()}.md", f"{first}{last} signed"):
            self.assertEqual(privacy.locate(f"{first} {last}", [("a.md:1", line)], allowed), [], line)

    def test_a_decided_term_still_covers_itself_once_the_line_is_decoded(self):
        line = [("a.md:1", "call +35 3452 754796 or see Pokus &afe; Mobes")]
        for decided in (privacy.Decided(flagged_words=["+35 3452 754796"]), privacy.Decided(passable_words=["+35 3452 754796"])):
            self.assertEqual(privacy.locate("+35 3452 754796", line, decided), [])

    def test_a_repo_allow_counts_only_on_a_confirmed_private_remote(self):
        self.terms.write_text(f"{PERSON} = allow:owner/repo\n")
        self.assertFalse(privacy.is_passable(PERSON, privacy.decided_for(None, "owner/repo", False).passable))
        self.assertTrue(privacy.is_passable(PERSON, privacy.decided_for(None, "owner/repo", True).passable))

    def test_a_flagged_term_wrapped_in_a_commit_message_comes_back(self):
        self.terms.write_text("Nekimeloro Bank = Larkspur\n")
        decided = privacy.decided_for(None, None, False)
        items = [("commit 1a2b", "fix: renewals for the Nekimeloro"), ("commit 1a2b", "Bank team.")]
        self.assertEqual(privacy.find("Nekimeloro Bank", privacy.Text(items), decided), (["commit 1a2b"], "wrapped"))
        both = [("a.md:1", "Nekimeloro Bank and Nekimeloro"), ("a.md:2", "Bank agreed")]
        self.assertEqual(privacy.find("Nekimeloro Bank", privacy.Text(both), decided), (["a.md:1"], "wrapped"))

    def test_a_line_holding_one_word_of_a_reported_name_is_not_cached(self):
        first, last = PERSON.split()
        self.add("notes.md", f"call with {PERSON} about renewals\n{last} wants the draft\nplain line\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"extra:{PERSON}"}):
            self.review()
        cached = set((self.terms.parent / "reviewed.txt").read_text().split())
        version = hashlib.sha256(f"{privacy.MODEL}\0{privacy.system_prompt()}".encode()).hexdigest()[:12]
        key = lambda text: hashlib.sha256(f"{version}\0{text}".encode()).hexdigest()[:32]
        self.assertNotIn(key(f"{last} wants the draft"), cached)
        self.assertIn(key("plain line"), cached)

    def test_no_code_name_is_a_common_given_name_or_surname(self):
        for name in ("Rowan", "Linden", "Tansy", "Campion", "Yarrow", "Valerian", "Alder", "Clary"):
            self.assertNotIn(name, privacy.CODE_WORDS)

    def test_a_short_or_joined_word_of_a_reported_name_keeps_its_line_out_of_the_cache(self):
        self.add("notes.md", f"met {PERSON} and Qelvin Li\nLi owns the export job\nconst qelvinApi = 1\nplain line\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"extra:Qelvin Li"}):
            self.review()
        cached = set((self.terms.parent / "reviewed.txt").read_text().split())
        version = hashlib.sha256(f"{privacy.MODEL}\0{privacy.system_prompt()}".encode()).hexdigest()[:12]
        key = lambda text: hashlib.sha256(f"{version}\0{text}".encode()).hexdigest()[:32]
        self.assertNotIn(key("Li owns the export job"), cached)
        self.assertNotIn(key("const qelvinApi = 1"), cached)
        self.assertIn(key("plain line"), cached)

    def test_only_a_safe_list_code_name_passes_unreviewed(self):
        self.terms.write_text("zzfirmzz = Jordan\nzzotherzz = Larkspur\n")
        passable = privacy.decided_for(None, None, False).passable
        self.assertFalse(privacy.is_passable("Jordan", passable))
        self.assertTrue(privacy.is_passable("Larkspur", passable))

    def test_accents_do_not_hide_a_name(self):
        self.assertEqual(privacy.locate("Dorian Quello", [("a.md:1", "met Dorián Quéllo")], privacy.Decided()), ["a.md:1"])
        self.add("notes.md", "met Dorián Quéllo\nplain line\n", message="Dorian Quello signed off")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "extra:Dorian Quello"}):
            self.review()
        cached = set((self.terms.parent / "reviewed.txt").read_text().split())
        version = hashlib.sha256(f"{privacy.MODEL}\0{privacy.system_prompt()}".encode()).hexdigest()[:12]
        key = lambda text: hashlib.sha256(f"{version}\0{text}".encode()).hexdigest()[:32]
        self.assertNotIn(key("met Dorián Quéllo"), cached)

    def test_a_chunk_is_not_cached_when_the_reported_spelling_is_only_elsewhere(self):
        self.assertEqual(privacy.norm("Søren Łukasz Bjørn"), "soren lukasz bjorn")

        def answer(system, user):
            # The model reads "Sxren" (a spelling no fold covers) and reports it as "Soren".
            canary = next(re.search(rf"\b\w+ {last}\b", user) for last in privacy.CANARY_LAST if last in user)
            names = [{"term": canary.group(0)}]
            if "Sxren" in user or "Soren" in user:
                names.append({"term": "Soren"})
            return names, 0.0
        items = [("notes.md:1", "met Sxren today"), ("notes.md:2", "plain line"), ("commit 1a2b", "Soren signed off")]
        with mock.patch.object(privacy, "call_model", side_effect=answer), \
                mock.patch.object(privacy, "CHUNK_BYTES", 40):  # one chunk per line
            privacy.review_items(items, use_cache=True, decided=privacy.Decided())
        cached = set((self.terms.parent / "reviewed.txt").read_text().split())
        version = hashlib.sha256(f"{privacy.MODEL}\0{privacy.system_prompt()}".encode()).hexdigest()[:12]
        key = lambda text: hashlib.sha256(f"{version}\0{text}".encode()).hexdigest()[:32]
        self.assertNotIn(key("met Sxren today"), cached)  # "Soren" is found only in another chunk
        self.assertIn(key("plain line"), cached)

    def test_a_decomposed_name_keeps_its_words_whole(self):
        decomposed = "Ana Gómez"  # as text copied from a macOS file name can be
        self.assertIn("gomez", privacy.word_spellings(decomposed))
        self.assertIn("mueller", privacy.word_spellings("Müller"))
        self.assertEqual(privacy.safe_location("clients/gomez/notes.md:4", [decomposed], []),
                         "<location hidden: it holds part of a candidate>")

    def test_ascii_spellings_of_a_name_are_not_cached_or_shown(self):
        self.assertTrue({"torvald", "toervald"} <= privacy.word_spellings("Tørvald Quist"))
        self.assertIn("torvald", privacy.word_spellings("Tørvald"))
        self.assertEqual(privacy.safe_location("people/torvald.md:4", ["Tørvald Quist"], []),
                         "<location hidden: it holds part of a candidate>")
        self.add("notes.md", "Tørvald Quist approved\ncc torvald on the rollout\nplain line\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "extra:Tørvald Quist"}):
            self.review()
        cached = set((self.terms.parent / "reviewed.txt").read_text().split())
        version = hashlib.sha256(f"{privacy.MODEL}\0{privacy.system_prompt()}".encode()).hexdigest()[:12]
        key = lambda text: hashlib.sha256(f"{version}\0{text}".encode()).hexdigest()[:32]
        self.assertNotIn(key("cc torvald on the rollout"), cached)
        self.assertIn(key("plain line"), cached)

    def test_a_hand_picked_code_name_must_be_safe_or_already_in_use(self):
        self.two_pending()
        self.assertEqual(self.decide("p1=code:Jordan")[0], 2)
        self.terms.write_text("zzoldzz = Jordan\n")
        self.assertEqual(self.decide("p1=code:Jordan")[0], 0)  # reusing one you already have
        code, out, _ = self.run_cli("setup", "--check")
        self.assertIn("code name Jordan is not in the safe list", out)

    def test_a_location_holding_part_of_a_candidate_is_hidden(self):
        hidden = "<location hidden: it holds part of a candidate>"
        self.assertEqual(privacy.safe_location("contacts/tquarrell.md (file name)", ["Tamsin Quarrell"], []), hidden)
        self.assertEqual(privacy.safe_location("clients/nekimeloro/notes.md:4", ["Nekimeloro Bank"], []), hidden)
        self.assertEqual(privacy.safe_location("docs/setup.md:4", ["Nekimeloro Bank"], []), "docs/setup.md:4")

    def test_a_wrapped_copy_is_found_even_beside_a_one_line_copy(self):
        first, last = PERSON.split()
        items = [("a.md:1", f"met {PERSON}"), ("a.md:2", f"later {first}"), ("a.md:3", f"{last} again")]
        self.assertEqual(privacy.find(PERSON, privacy.Text(items), privacy.Decided()), (["a.md:1", "a.md:2"], "wrapped"))

    def test_the_account_name_is_hidden_in_any_path(self):
        with mock.patch.dict(os.environ, {"HOME": "/Users/example"}):
            self.assertEqual(scan.home_safe("/private/tmp/c-1/-Users-example-x/pr.md"), "/private/tmp/c-1/-Users-<user>-x/pr.md")
            self.assertEqual(privacy.tilde(Path("/Users/example/a")), "~/a")

    def test_two_letter_names_count_and_odd_answers_are_split(self):
        self.assertEqual(privacy.model_terms("Ng"), ["Ng"])
        self.assertEqual(privacy.model_terms("x"), [])
        self.assertEqual(privacy.model_terms("Big Co = Heron\nOther"), ["Big Co", "Heron", "Other"])

    def test_known_terms_are_hidden_in_any_spelling(self):
        self.assertEqual(privacy.safe_location("Nekimeloro_Bank/notes.md:3", [], ["Nekimeloro Bank"]),
                         "[term #1]/notes.md:3")

    def test_a_file_name_is_reviewed_and_hidden_in_the_output(self):
        self.add(f"{OTHER.replace(' ', '_')}.md", "plain text\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"extra:{OTHER.split()[0]}"}):
            code, out, _ = self.review()
        self.assertEqual(code, 1)
        self.assertIn("***", out)
        self.assertNotIn(OTHER.split()[0].lower(), out.lower())

    def test_commit_messages_and_author_names_are_reviewed_but_not_emails(self):
        self.add("notes.md", "plain text\n", message=f"fix: from review by {PERSON}")
        code, _, _ = self.review()
        self.assertEqual(code, 1)
        self.assertEqual([c["locations"][0][:7] for c in self.pending()], ["commit "])
        (self.repo / "more.md").write_text("plain\n")
        git(self.repo, "add", "-A")
        subprocess.run(["git", "commit", "-q", "-m", "more"], cwd=self.repo, check=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": OTHER, "GIT_AUTHOR_EMAIL": "1+x@users.noreply.github.com",
                            "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": "author@example.com"})
        self.review()
        self.assertIn(OTHER, [c["term"] for c in self.pending()])
        sent = "".join(call["stdin"] for call in self.calls())
        self.assertNotIn("noreply", sent)

    def test_range_mode_reviews_exactly_those_commits(self):
        self.add("a.md", f"{PERSON}\n")
        (self.repo / "b.md").write_text(f"{OTHER}\n")  # not committed
        code, _, _ = self.review("--range", "origin/main..HEAD")
        self.assertEqual(code, 1)
        self.assertEqual([c["term"] for c in self.pending()], [PERSON])

    def test_a_remote_path_file_is_reviewed(self):
        body = self.repo.parent / "pr-body.md"
        body.write_text(f"thanks {OTHER}\n")
        code, _, _ = self.review("--range", "origin/main..HEAD", "--remote-path", str(body))
        self.assertEqual(code, 1)

    # Failing closed

    def test_a_failed_call_stops_with_exit_two(self):
        self.add("notes.md", "plain text\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "fail"}):
            code, _, err = self.review()
        self.assertEqual(code, 2)
        self.assertIn("PRIVACY_REVIEW_WAIVE=1", err)
        self.assertEqual(len(self.calls()), 2)  # one retry

    def test_an_answer_missing_the_canary_is_not_trusted(self):
        self.add("notes.md", f"met {PERSON}\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "no-canary"}):
            code, _, err = self.review()
        self.assertEqual(code, 2)
        self.assertIn("check name", err)

    def test_a_missing_cli_stops_with_exit_two(self):
        self.add("notes.md", "plain text\n")
        with mock.patch.object(privacy.shutil, "which", return_value=None):
            code, _, err = self.review()
        self.assertEqual(code, 2)
        self.assertIn("not on PATH", err)

    def test_an_error_never_quotes_the_models_own_words(self):
        self.add("notes.md", f"met {PERSON}\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"no-structured:{PERSON}"}):
            code, out, err = self.review()
        self.assertEqual(code, 2)
        self.assertNotIn(PERSON.lower(), (out + err).lower())

    # Names must not slip through for the way they are written

    def test_a_real_name_sharing_the_canary_surname_is_kept(self):
        canary, last = "Ilsa Rolalago", "Rolalago"
        self.assertTrue(privacy.is_canary(" ilsa  rolalago ", canary, last))
        self.assertTrue(privacy.is_canary("Rolalago", canary, last))
        self.assertFalse(privacy.is_canary("Ogut Rolalago", canary, last))
        self.assertFalse(privacy.is_canary("Batimaza Dazi", canary, last))

    def test_the_canary_never_uses_a_surname_already_in_the_chunk(self):
        chunk = [("a.md:1", " ".join(privacy.CANARY_LAST[:-1]))]
        sent = []
        with mock.patch.object(privacy, "call_model",
                               side_effect=lambda system, user: (sent.append(user), ([{"term": privacy.CANARY_LAST[-1]}], 0))[1]):
            privacy.review_chunk("system", chunk, privacy.random.Random(1))
        self.assertIn(privacy.CANARY_LAST[-1], sent[0])

    def test_a_name_written_with_other_spacing_or_quotes_is_still_found(self):
        self.add("notes.md", f"met {PERSON.replace(' ', '  ')} and I’Gunogepo\n")
        for term in ("E'Itazofez", PERSON):  # the model's spelling differs from the text's
            with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"extra:{term}"}):
                self.assertEqual(self.review("--no-cache")[0], 1)
        self.assertEqual({c["term"] for c in self.pending()}, {"E'Itazofez", PERSON})

    def test_a_chunk_with_a_name_the_code_cannot_find_is_reviewed_again(self):
        self.add("notes.md", "plain text\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"extra:{OTHER}"}):
            self.review()
            self.review()
        self.assertEqual(len(self.calls()), 2)

    def test_a_long_line_is_split_with_overlap_so_no_name_is_cut(self):
        text = "x" * 393 + PERSON + " " + "y" * 200
        pieces = [piece for _, piece in privacy.prepare([("a.md:1", text)])]
        self.assertTrue(any(PERSON in piece for piece in pieces))

    def test_lines_in_any_script_are_reviewed(self):
        self.assertEqual(len(privacy.prepare([("a.md:1", "Isifuse Fuvoru"), ("a.md:2", "--- ***")])), 1)

    # Output stays safe to paste

    def test_review_output_hides_known_terms_and_underscored_candidates(self):
        term = "zz" + "acmeclient" + "zz"
        self.terms.write_text(f"{term}\n")
        self.add(f"{term}.md", "neutral\n")
        git(self.repo, "push", "-q", "origin", "main")
        (self.repo / f"{term}.md").write_text(f"neutral\nmet {PERSON}\n")
        self.add(f"{OTHER.replace(' ', '_')}.md", "neutral\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"extra:{OTHER}"}):
            code, out, _ = self.review()
        self.assertEqual(code, 1)
        self.assertNotIn(term, out.lower())
        self.assertNotIn(OTHER.split()[0].lower(), out.lower())
        self.assertNotIn(PERSON.lower(), out.lower())

    def test_paths_under_home_are_shown_with_a_tilde(self):
        self.assertEqual(privacy.tilde(Path.home() / "a" / "b"), "~/a/b")
        self.assertEqual(privacy.tilde(Path("/opt/x")), "/opt/x")

    def test_a_push_url_with_a_credential_is_never_a_repo_key(self):
        self.assertIsNone(privacy.repo_key_for(self.repo, "https://user:secret@example.invalid/a/b/c.git"))
        self.assertEqual(privacy.repo_key_for(self.repo, "git@github.com:Owner/Repo.git"), "owner/repo")

    def test_too_many_calls_stops_with_exit_two(self):
        self.add("big.md", "".join(f"line {i} " + "x" * 300 + "\n" for i in range(200)))
        code, _, err = self.review("--max-calls", "2")
        self.assertEqual(code, 2)
        self.assertIn("over the limit", err)

    # Filtering by what terms.txt already decides

    def test_an_allowed_term_is_dropped_but_a_longer_name_holding_it_is_not(self):
        self.terms.write_text(f"{PARTNER.split()[0]} = allow\n")
        self.add("notes.md", f"Data from {PARTNER.split()[0]} only.\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"extra:{PARTNER.split()[0]}"}):
            code, _, _ = self.review()
        self.assertEqual(code, 0)
        self.terms.write_text(f"{PARTNER} = allow\n")
        self.add("more.md", f"see {PARTNER} and {PARTNER.split()[0]} Labs.\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": f"extra:{PARTNER.split()[0]}"}):
            code, _, _ = self.review()
        self.assertEqual(code, 1)  # the bare first word occurs outside the allowed phrase

    def test_a_safe_list_code_name_in_the_text_is_not_asked_about(self):
        self.terms.write_text("zzfirmzz = Dediki\n")
        self.add("notes.md", "Dediki Firun runs the batch.\n")
        code, _, _ = self.review()
        self.assertEqual(code, 1)  # "Dediki Firun" is more than the code name
        self.add("more.md", "The client is Dediki.\n")
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "extra:Dediki"}):
            code, _, _ = self.review("--range", "HEAD~1..HEAD")
        self.assertEqual(code, 0)

    # Cache and sticky candidates

    def test_lines_already_reviewed_make_no_new_call(self):
        self.add("notes.md", "plain text\n")
        self.review()
        self.review()
        self.assertEqual(len(self.calls()), 1)

    def test_a_pending_candidate_stays_until_decided_even_if_the_model_skips_it(self):
        self.add("notes.md", f"met {PERSON}\n")
        self.review()
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_MODE": "canary-only"}):
            code, out, _ = self.review()
        self.assertEqual(code, 1)
        self.assertIn("candidate p1", out)

    # Decisions

    def decide(self, *answers: str) -> tuple[int, str, str]:
        return self.run_cli("decide", "--repo", str(self.repo), *answers)

    def two_pending(self) -> None:
        self.add("notes.md", f"met {PERSON} and {OTHER}\n")
        self.assertEqual(self.review()[0], 1)

    def test_code_writes_a_new_code_name_the_scan_then_prints(self):
        self.two_pending()
        code, out, _ = self.decide("p1=code")
        self.assertEqual(code, 0)
        entry = scan.read_terms_file(self.terms)[PERSON.lower()]
        self.assertIn(entry.code, privacy.CODE_WORDS)
        self.assertIn(f"code name {entry.code}", out)
        self.assertNotIn(PERSON.lower(), out.lower())
        self.assertEqual([c["id"] for c in self.pending()], ["p2"])
        if os.name != "nt":  # Windows has no owner-only file mode bits to check
            self.assertEqual(stat.S_IMODE(self.terms.stat().st_mode), 0o600)

    def test_each_choice_writes_its_line(self):
        self.two_pending()
        self.decide("p1=remove", "p2=repo")
        entries = scan.read_terms_file(self.terms)
        self.assertTrue(entries[PERSON.lower()].bare)
        self.assertEqual(entries[OTHER.lower()].repos, {str(self.remote)})
        self.add("more.md", f"{PARTNER} {PERSON}\n")
        self.review()
        self.decide("p3=code:Larkspur")
        self.assertEqual(scan.read_terms_file(self.terms)[PARTNER.lower()].code, "Larkspur")

    def test_an_allowed_candidate_is_not_asked_again(self):
        self.two_pending()
        self.decide("p1=allow", "p2=allow")
        self.assertEqual(self.review("--no-cache")[0], 0)

    def test_a_bad_answer_writes_nothing(self):
        self.two_pending()
        for answers in (["p9=code"], ["p1=keep"], ["p1=code:heron"], ["p1=code:Allow"], ["p1=allow:x"],
                        ["p1=code", "p1=allow"]):
            code, _, _ = self.decide(*answers)
            self.assertEqual(code, 2, answers)
            self.assertFalse(self.terms.exists(), answers)

    def test_code_names_already_used_are_not_picked_again(self):
        self.terms.write_text("".join(f"zz{i}zz = {w}\n" for i, w in enumerate(privacy.CODE_WORDS[:-1])))
        self.two_pending()
        self.decide("p1=code")
        self.assertEqual(scan.read_terms_file(self.terms)[PERSON.lower()].code, privacy.CODE_WORDS[-1])

    def test_add_records_known_terms_from_a_file_without_printing_them(self):
        source = self.repo.parent / "new-terms.txt"
        source.write_text(f"# from the task\n{PERSON}\n{OTHER} = Larkspur\n{PERSON}\n")
        code, out, err = self.run_cli("add", "--from", str(source))
        self.assertEqual(code, 0)
        self.assertNotIn(PERSON.lower(), (out + err).lower())
        entries = scan.read_terms_file(self.terms)
        self.assertTrue(entries[PERSON.lower()].bare)
        self.assertEqual(entries[OTHER.lower()].code, "Larkspur")
        self.assertEqual(self.run_cli("add", "--from", str(source))[0], 0)
        self.assertEqual(self.terms.read_text().count(PERSON), 1)
        source.write_text("ab\n")
        self.assertEqual(self.run_cli("add", "--from", str(source))[0], 2)

    # Migration and setup

    def test_migrate_merges_old_files_without_printing_a_term(self):
        folder = self.terms.parent
        self.terms.write_text(f"# mine\n{PERSON}\n{OTHER}\n")
        (folder / "aliases.txt").write_text(f"# codes\n{PERSON.upper()} = Larkspur\n")
        (folder / "allow.txt").write_text(f"git@github.com:Owner/Repo.git {OTHER}\n")
        code, out, err = self.run_cli("migrate")
        self.assertEqual(code, 0)
        self.assertNotIn(PERSON.lower(), (out + err).lower())
        self.assertNotIn(OTHER.lower(), (out + err).lower())
        entries = scan.read_terms_file(self.terms)
        self.assertEqual(entries[PERSON.lower()].code, "Larkspur")
        self.assertFalse(entries[PERSON.lower()].bare)  # the bare line became the code-name line
        self.assertEqual(entries[OTHER.lower()].repos, {"owner/repo"})
        self.assertEqual(scan.legacy_files(), [])
        self.assertEqual(len(list(folder.glob("*.bak-*"))), 2)
        self.assertEqual(self.run_cli("migrate")[0], 0)  # nothing left to do

    def test_migrate_with_a_bad_line_changes_nothing(self):
        self.terms.write_text(f"{PERSON}\n")
        (self.terms.parent / "aliases.txt").write_text(f"{PERSON} = lowercase\n")
        code, _, err = self.run_cli("migrate")
        self.assertEqual(code, 2)
        self.assertIn("aliases.txt line 1", err)
        self.assertEqual(self.terms.read_text(), f"{PERSON}\n")
        self.assertTrue((self.terms.parent / "aliases.txt").exists())

    def test_setup_creates_a_private_terms_file_and_check_changes_nothing(self):
        code, out, _ = self.run_cli("setup", "--check")
        self.assertEqual(code, 1)
        self.assertIn("missing", out)
        self.assertFalse(self.terms.exists())
        self.assertEqual(self.run_cli("setup")[0], 0)
        if os.name != "nt":  # Windows has no owner-only file mode bits to check
            self.assertEqual(stat.S_IMODE(self.terms.stat().st_mode), 0o600)
        self.assertEqual(scan.read_terms_file(self.terms), {})
        self.assertEqual(self.run_cli("setup", "--check")[0], 0)


if __name__ == "__main__":
    unittest.main()
