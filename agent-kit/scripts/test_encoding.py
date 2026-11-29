"""agents.py names an encoding for every file it opens, so a Windows code page never decides it.

The child runs with Python's encoding warning turned into an error (3.10 or newer), so a bare open()
fails on every OS, even where the default is already UTF-8.
"""
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
AGENT = "---\nname: scout\ndescription: Looks.\ntools: Read\nmodel: haiku\n---\nArrow \u2190 here.\n"
CHILD = """
import sys
sys.path.insert(0, sys.argv[1])
import agents
root, home = sys.argv[2:4]
agents.sync(root, home, out=lambda line: None)
sys.exit(agents.sync(root, home, apply=False, out=lambda line: None))
"""


@unittest.skipIf(sys.version_info < (3, 10), "EncodingWarning needs Python 3.10")
class Encoding(unittest.TestCase):
    def test_sync_and_check_never_rely_on_the_default_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, home = os.path.join(tmp, "repo"), os.path.join(tmp, "home")
            os.makedirs(os.path.join(root, "agents"))
            with open(os.path.join(root, "agents", "scout.md"), "w", encoding="utf-8") as handle:
                handle.write(AGENT)
            result = subprocess.run(
                [sys.executable, "-I", "-X", "utf8=0", "-X", "warn_default_encoding",
                 "-W", "error::EncodingWarning", "-c", CHILD, SCRIPTS, root, home],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(result.returncode, 0, result.stderr)
            with open(os.path.join(home, ".codex", "agents", "scout.toml"), encoding="utf-8") as handle:
                self.assertIn("\u2190", handle.read())


if __name__ == "__main__":
    unittest.main()
