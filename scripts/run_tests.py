"""Run every Python test file in the kit, each in its own process, as CI does.

  python3 -I scripts/run_tests.py            all tests
  python3 -I scripts/run_tests.py --portable skip the agent kit's install tests (they need symlinks)
"""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SYMLINK_TESTS = {"test_install_hooks.py", "test_agents.py", "test_hub_fetch_rule.py"}


def main():
    portable = "--portable" in sys.argv
    files = sorted(p for p in ROOT.rglob("test_*.py") if "node_modules" not in p.parts)
    failed = []
    for path in files:
        if portable and path.name in SYMLINK_TESTS:
            print(f"skip  {path.relative_to(ROOT)}")
            continue
        result = subprocess.run([sys.executable, "-I", str(path)], cwd=path.parent, capture_output=True, text=True)
        status = "ok" if result.returncode == 0 else "FAIL"
        print(f"{status:5} {path.relative_to(ROOT)}")
        if result.returncode:
            failed.append(path)
            print(result.stdout[-2000:] + result.stderr[-2000:])
    print(f"{len(files)} file(s), {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
