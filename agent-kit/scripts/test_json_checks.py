"""json_checks.py: one path spelled several ways still counts as the same guard."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import json_checks  # noqa: E402

GUARD = "C:/demo/.claude/hooks/bash-guard.py"
GIT_BASH = "/c/demo/.claude/hooks/bash-guard.py"


class Registers(unittest.TestCase):
    def test_git_bash_backslash_and_drive_spellings_match(self):
        backslashes = GUARD.replace("/", chr(92)).replace("C:", "c:")
        for spelling in (GUARD, GIT_BASH, backslashes):
            for guard in (GUARD, GIT_BASH):
                self.assertTrue(json_checks.registers(json_checks.entry(spelling), guard), (spelling, guard))

    def test_another_file_or_matcher_does_not_count(self):
        other = json_checks.entry("C:/elsewhere/.claude/hooks/bash-guard.py")
        self.assertFalse(json_checks.registers(other, GUARD))
        edit_only = json_checks.entry(GUARD)
        edit_only["hooks"]["PreToolUse"][0]["matcher"] = "Edit"
        self.assertFalse(json_checks.registers(edit_only, GUARD))
        for broken in ({}, [], {"hooks": None}, {"hooks": {"PreToolUse": [1]}}):
            self.assertFalse(json_checks.registers(broken, GUARD), broken)


class HidesAttribution(unittest.TestCase):
    """Only the form every Claude Code version reads counts: empty commit and pr texts, sessionUrl false."""

    def test_the_entry_we_write_hides_it(self):
        self.assertTrue(json_checks.hides_attribution(json_checks.entry(GUARD)))
        self.assertTrue(json_checks.hides_attribution({"attribution": {"commit": "", "pr": "", "sessionUrl": False}}))

    def test_unset_partial_custom_or_version_bound_forms_do_not(self):
        hidden = {"commit": "", "pr": "", "sessionUrl": False}
        for data in ({}, [], {"attribution": True}, {"attribution": None}, {"attribution": {}},
                     {"attribution": False},  # older versions reject it and skip the whole file
                     {"attribution": {"commit": "", "pr": ""}},  # the session link stays on
                     {"attribution": dict(hidden, sessionUrl=0)},
                     {"attribution": dict(hidden, commit="Co-Authored-By: x <x@y.z>")},
                     {"attribution": dict(hidden, pr="made by a tool")},
                     {"includeCoAuthoredBy": False}):
            self.assertFalse(json_checks.hides_attribution(data), data)


if __name__ == "__main__":
    unittest.main()
