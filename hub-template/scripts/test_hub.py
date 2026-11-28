"""Tests for hub.py. Each test builds a small throwaway hub."""
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = importlib.util.spec_from_file_location("hub", os.path.join(HERE, "hub.py"))
hub = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hub)

PROJECT = """---
title: {title}
type: project
status: active
summary: A summary.
aliases: [{alias}]
updated: 2026-11-05
---

## Goal

{goal}

## Status

Now.

## Decisions

None.

## Next steps

- One.

## Open questions

- None.
"""
DECISION = """---
title: {title}
type: decision
status: {status}
summary: A decision.
aliases: []
updated: 2026-11-05
---

## Context

C.

## Decision

D.

## Consequences

E.

## Alternatives

F.
"""
LONG = "This sentence is long enough to count as a fact with its own home in the hub."


class HubTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.saved = (hub.ROOT, hub.today)
        hub.ROOT = self.root
        hub.today = lambda: "2026-11-05"
        self.addCleanup(self.restore)
        shutil.copytree(os.path.join(HERE, "..", "templates"), os.path.join(self.root, "templates"))
        for folder in ("projects", "decisions", "tools", "learned", "inbox"):
            os.makedirs(os.path.join(self.root, folder))

    def restore(self):
        hub.ROOT, hub.today = self.saved

    def write(self, path, text):
        with open(os.path.join(self.root, path), "w", encoding="utf-8") as handle:
            handle.write(text)

    def project(self, slug, title, alias="zzz", goal="Goal text."):
        self.write(f"projects/{slug}.md", PROJECT.format(title=title, alias=alias, goal=goal))

    def index(self):
        with redirect_stdout(io.StringIO()):
            hub.cmd_index()

    def run_check(self):
        self.index()
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = hub.check()
        return code, buffer.getvalue()

    def run_new(self, kind, title):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = hub.cmd_new(kind, title)
        return code, buffer.getvalue()

    def test_clean_hub_passes(self):
        self.project("alpha", "Alpha")
        code, out = self.run_check()
        self.assertEqual(code, 0, out)

    def test_stale_index_fails(self):
        self.project("alpha", "Alpha")
        self.index()
        self.project("beta", "Beta project", alias="bbb")
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = hub.check()
        self.assertEqual(code, 1)
        self.assertIn("INDEX.md is out of date", buffer.getvalue())

    def test_inbox_capture_does_not_change_index(self):
        self.project("alpha", "Alpha")
        self.index()
        self.write("inbox/2026-11-05-idea.md", "thought")
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = hub.check()
        self.assertEqual(code, 0, buffer.getvalue())

    def test_same_sentence_inside_paragraphs_fails(self):
        self.project("alpha", "Alpha", goal=f"First words. {LONG}")
        self.project("beta", "Beta project", alias="bbb", goal=f"{LONG} Last words.")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("repeats text", out)

    def test_same_table_cell_fails(self):
        self.project("alpha", "Alpha", goal=f"| A | {LONG} |")
        self.project("beta", "Beta project", alias="bbb", goal=f"| B | {LONG} |")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("repeats text", out)

    def test_same_link_on_two_pages_passes(self):
        self.write("decisions/2026-11-05-a-choice.md", DECISION.format(title="A choice", status="accepted"))
        link = "- [A long link title that would otherwise count as a repeated fact here](../decisions/2026-11-05-a-choice.md)"
        self.project("alpha", "Alpha", goal=link)
        self.project("beta", "Beta project", alias="bbb", goal=link)
        code, out = self.run_check()
        self.assertEqual(code, 0, out)

    def test_alias_used_twice_fails(self):
        self.project("alpha", "Alpha", alias="shared name")
        self.project("beta", "Beta project", alias="shared name")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("already used", out)

    def test_close_titles_fail(self):
        self.project("phone-lab", "Phone lab")
        self.project("phone-labs", "Phone labs", alias="bbb")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("too close", out)

    def test_missing_section_and_bad_status_fail(self):
        text = PROJECT.format(title="Alpha", alias="a1", goal="g").replace("## Next steps", "## Later").replace("status: active", "status: wip")
        self.write("projects/alpha.md", text)
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("missing section '## Next steps'", out)
        self.assertIn("status wip", out)

    def test_broken_relative_link_fails(self):
        self.project("alpha", "Alpha", goal="See [x](../decisions/gone.md).")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("broken link", out)

    def test_new_refuses_close_title_or_alias(self):
        self.project("phone-lab", "Phone lab", alias="spare phone")
        code, out = self.run_new("project", "Spare phones")
        self.assertEqual(code, 1)
        self.assertIn("Update it instead", out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "projects", "spare-phones.md")))

    def test_new_decision_uses_date_and_allows_similar_replacement(self):
        self.write("decisions/2026-01-01-use-ntfy-for-phone-alerts.md", DECISION.format(title="Use ntfy for phone alerts", status="accepted"))
        code, out = self.run_new("decision", "Use sms for phone alerts")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.exists(os.path.join(self.root, "decisions", "2026-11-05-use-sms-for-phone-alerts.md")))

    def test_new_decision_refuses_same_live_title(self):
        self.write("decisions/2026-01-01-use-ntfy.md", DECISION.format(title="Use ntfy", status="accepted"))
        code, _ = self.run_new("decision", "Use ntfy")
        self.assertEqual(code, 1)

    def test_superseded_decision_may_share_a_title(self):
        self.write("decisions/2026-01-01-use-ntfy.md", DECISION.format(title="Use ntfy", status="superseded"))
        self.write("decisions/2026-02-01-use-ntfy.md", DECISION.format(title="Use ntfy", status="accepted"))
        code, out = self.run_check()
        self.assertEqual(code, 0, out)

    def test_unfilled_new_page_fails_until_placeholders_go(self):
        self.run_new("learned", "Row locks")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("placeholder", out)

    def test_find_ranks_title_over_body_and_matches_word_forms(self):
        self.project("alpha", "Alpha", goal="Mentions phones here.")
        self.project("phone-notes", "Phone notes", alias="bbb")
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            hub.cmd_find(["phone"])
        lines = buffer.getvalue().strip().splitlines()
        self.assertIn("phone-notes", lines[0])
        self.assertEqual(len(lines), 2)

    def run_find(self, *words):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = hub.cmd_find(list(words))
        return code, buffer.getvalue().strip().splitlines()

    def test_find_ranks_a_rare_word_over_a_common_one(self):
        self.project("alpha", "Alpha", goal="Sensor notes. Sensor again.")
        self.project("beta", "Beta", alias="bbb", goal="Sensor and tomato.")
        self.project("gamma", "Gamma", alias="ccc", goal="Sensor sensor sensor.")
        code, lines = self.run_find("sensor", "tomato")
        self.assertEqual(code, 0)
        self.assertIn("projects/beta.md", lines[0])
        self.assertEqual(len(lines), 3)

    def test_find_skips_stop_words_and_short_numbers(self):
        self.project("alpha", "Alpha", goal="The plan has 12 steps.")
        self.assertEqual(self.run_find("the")[1][0][:8], "no match")
        self.assertEqual(self.run_find("12")[1][0][:8], "no match")
        self.assertEqual(self.run_find("!!!")[0], 2)

    def test_find_matches_whole_words_and_says_so(self):
        # Porter stems whole words, so a part of a word no longer matches, as it did before hub#3.
        self.project("alpha", "Alpha", goal="We moved the notes to PostgreSQL.")
        code, lines = self.run_find("postgres")
        self.assertEqual(code, 0)
        self.assertIn("not parts of words", lines[0])
        self.assertIn("projects/alpha.md", self.run_find("postgresql")[1][0])

    def test_find_covers_inbox_notes(self):
        self.project("alpha", "Alpha")
        self.write("inbox/2026-11-05-solar-idea.md", "A charger for the garden.")
        code, lines = self.run_find("chargers")
        self.assertIn("inbox/2026-11-05-solar-idea.md  [unfiled]", lines[0])

    def build(self, commit="a" * 40):
        out = os.path.join(tempfile.mkdtemp(), "index")
        self.addCleanup(shutil.rmtree, os.path.dirname(out))
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = hub.cmd_build(out, commit)
        return code, out, buffer.getvalue()

    def test_build_writes_docs_and_every_shard(self):
        self.project("alpha", "Alpha", goal="Tomatoes.")
        code, out, text = self.build()
        self.assertEqual(code, 0, text)
        self.assertEqual(len(os.listdir(os.path.join(out, "shards"))), 256)
        with open(os.path.join(out, "docs.json"), encoding="utf-8") as handle:
            meta = json.load(handle)
        self.assertEqual((meta["format"], meta["commit"]), (1, "a" * 40))
        self.assertEqual(meta["docs"][0][0], "projects/alpha.md")
        term = "tomato"
        with open(os.path.join(out, "shards", hub.shard_of(term) + ".json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)[term], [[0, 1]])

    def test_build_refuses_bad_targets(self):
        inside = os.path.join(self.root, "index")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(hub.cmd_build(inside, "a" * 40), 2)
            self.assertEqual(hub.cmd_build(self.root, "a" * 40), 2)
        self.assertEqual(self.build(commit="main")[0], 2)
        busy = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, busy)
        open(os.path.join(busy, "x"), "w").close()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(hub.cmd_build(busy, "a" * 40), 2)

    def test_empty_hub_builds_an_empty_index(self):
        meta, shards, _ = hub.build_index("a" * 40, "")
        self.assertEqual((meta["docs"], meta["avgdl"]), ([], 1))
        self.assertEqual(hub.rank(meta, lambda term: None, ["anything"]), [])

    def test_check_fails_on_pages_search_would_skip(self):
        self.project("alpha", "Alpha")
        self.write("inbox/2026-11-05-Phone_Idea.md", "thought")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("inbox/2026-11-05-Phone_Idea.md: search skips it", out)
        os.remove(os.path.join(self.root, "inbox/2026-11-05-Phone_Idea.md"))
        try:
            os.symlink(os.path.join(self.root, "projects/alpha.md"), os.path.join(self.root, "projects/beta.md"))
        except OSError:
            self.skipTest("this system cannot make symlinks (Windows without Developer Mode)")
        self.assertEqual(hub.search_gaps(), ["projects/beta.md: search skips it. Use a regular file named with a-z, 0-9 and -."])

    def test_check_fails_on_a_merged_index(self):
        self.project("alpha", "Alpha")
        self.write("docs.json", "{}")
        os.makedirs(os.path.join(self.root, "shards"))
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("docs.json: the search index belongs only on the search-index branch", out)
        self.assertIn("shards: the search index", out)

    def test_terms_reads_a_json_array(self):
        stdin = sys.stdin
        self.addCleanup(setattr, sys, "stdin", stdin)
        buffer = io.StringIO()
        sys.stdin = io.TextIOWrapper(io.BytesIO('["Searching CAFÉS", ""]'.encode("utf-8")), encoding="cp1252")
        with redirect_stdout(buffer):
            self.assertEqual(hub.cmd_terms(), 0)
        self.assertEqual(json.loads(buffer.getvalue()), [["search", "cafe"], []])
        sys.stdin = io.TextIOWrapper(io.BytesIO(b'{"not": "a list"}'))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(hub.cmd_terms(), 2)

    def test_a_stem_that_cuts_a_character_keeps_a_replacement(self):
        # Porter drops one byte of U+438E here; SQLite then holds bytes that are not UTF-8.
        self.assertEqual(hub.tokens(["a䎎ing"]), [["a�"]])

    def test_missing_fts5_stops_clearly(self):
        class NoFts5:
            def execute(self, sql, *args):
                raise sqlite3.OperationalError("no such module: fts5")

        saved = sqlite3.connect
        self.addCleanup(setattr, sqlite3, "connect", saved)
        sqlite3.connect = lambda *args: NoFts5()
        with self.assertRaises(SystemExit) as stop:
            hub.tokens(["word"])
        self.assertIn("has no FTS5", str(stop.exception.code))

    def test_conflict_markers_fail(self):
        self.project("alpha", "Alpha", goal="<<<<<<< HEAD\nOne.\n=======\nTwo.\n>>>>>>> other")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("conflict markers", out)

    def test_impossible_inbox_date_fails_cleanly(self):
        self.write("inbox/2026-13-45-idea.md", "thought")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("must start with", out)

    def test_old_inbox_item_warns_and_bad_name_fails(self):
        self.write("inbox/2026-01-01-old.md", "thought")
        code, out = self.run_check()
        self.assertEqual(code, 0, out)
        self.assertIn("older than", out)
        self.write("inbox/note.md", "thought")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("must start with", out)


class SharedSearchTest(unittest.TestCase):
    """The parts of search the connector must match, checked against this repo's real files."""

    def test_search_fixture_is_current(self):
        spec = importlib.util.spec_from_file_location("search_fixture", os.path.join(HERE, "search_fixture.py"))
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        with open(fixture.OUT, encoding="utf-8") as handle:
            written = handle.read()
        self.assertEqual(written, fixture.render(fixture.make()),
                         "Search changed, or SQLite tokenizes differently here. If the change is meant, "
                         "run python3 -I scripts/search_fixture.py and copy the file to the connector.")

    def test_index_branch_name_agrees_everywhere(self):
        branch = hub.INDEX_BRANCH
        with open(os.path.join(HERE, "hub.py"), encoding="utf-8") as handle:
            # dotagents scripts/hub_fetch_rule.py reads the name from exactly this line shape.
            self.assertIn(f'\nINDEX_BRANCH = "{branch}"', handle.read())
        expected = {
            ".github/workflows/index.yml": f"HEAD:refs/heads/{branch}",
            ".github/workflows/check.yml": f"branches-ignore: [{branch}]",
            "AGENTS.md": f"--exclude=refs/remotes/origin/{branch}",
        }
        for path, text in expected.items():
            with open(os.path.join(HERE, "..", path), encoding="utf-8") as handle:
                self.assertIn(text, handle.read(), path)


if __name__ == "__main__":
    unittest.main()
