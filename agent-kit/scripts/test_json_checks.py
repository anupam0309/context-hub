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


if __name__ == "__main__":
    unittest.main()
