"""Tests for device_todo.py against a throwaway to-do file and device name."""
import datetime
import importlib.util
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "device_todo.py")
TABLE = """Devices: mac, windows

| ID | Added | Step | Done on |
|---|---|---|---|
| 1 | 2026-11-01 | Type a private file | mac |
| 2 | 2026-11-08 | Install a tool |  |
"""


class DeviceTodo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.todo = os.path.join(tmp.name, "device-todo.md")
        self.name = os.path.join(tmp.name, "device-name")
        with open(self.todo, "w") as handle:
            handle.write(TABLE)
        spec = importlib.util.spec_from_file_location("device_todo", SCRIPT)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.mod.TODO, self.mod.NAME_FILE = self.todo, self.name

    def be(self, device):
        with open(self.name, "w") as handle:
            handle.write(device + "\n")

    def run_report(self, check=True, today=datetime.date(2026, 11, 10)):
        out = io.StringIO()
        with redirect_stdout(out):
            code = self.mod.report(check, today)
        return code, out.getvalue()

    def test_lists_only_steps_this_device_has_not_done(self):
        self.be("mac")
        code, out = self.run_report()
        self.assertEqual(code, 1)
        self.assertNotIn("#1 Type", out)
        self.assertIn("TODO     #2 Install a tool", out)

    def test_unnamed_device_is_asked_to_pick_a_name(self):
        code, out = self.run_report()
        self.assertEqual(code, 1)
        self.assertIn("DEVICE", out)

    def test_no_steps_needs_no_device_name(self):
        with open(self.todo, "w") as handle:
            handle.write("Devices:\n\n| ID | Added | Step | Done on |\n|---|---|---|---|\n")
        code, out = self.run_report()
        self.assertEqual(code, 0, out)
        self.assertNotIn("DEVICE", out)

    def test_done_on_every_device_deletes_the_row(self):
        self.be("windows")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.mod.mark_done("1"), 0)
        with open(self.todo) as handle:
            text = handle.read()
        self.assertNotIn("Type a private file", text)
        self.assertIn("Install a tool", text)

    def test_done_on_one_device_keeps_the_row(self):
        self.be("windows")
        with redirect_stdout(io.StringIO()):
            self.mod.mark_done("2")
        with open(self.todo) as handle:
            self.assertIn("| 2 | 2026-11-08 | Install a tool | windows |", handle.read())

    def test_old_rows_are_flagged_for_cleanup(self):
        self.be("mac")
        _, out = self.run_report(today=datetime.date(2026, 12, 15))
        self.assertIn("STALE    #1", out)


if __name__ == "__main__":
    unittest.main()
