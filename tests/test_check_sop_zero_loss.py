#!/usr/bin/env python3
"""The SOP zero-loss check discriminates (DEC8 WS23-d).

Planted-negative control: in a throwaway repository, removing one SOP content
line must FAIL the check, and an untouched tree must PASS. Run from the
repository root: python3 -I tests/test_check_sop_zero_loss.py

The throwaway repository is created under TMPDIR (the lane's tmp on the
portable drive), never in /tmp or $HOME.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "scripts", "check-sop-zero-loss.py")
DOC = ".claude/skills/signature-presentation/keeper.md"

DOC_BODY = """# Keeper

### SOP 9.1 -- First rule
Every deck opens with the client's own words.

### SOP 9.2 -- Second rule
No slide ships without a verified source.
"""


def run(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


class ZeroLossCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sop-zero-loss-", dir=os.environ.get("TMPDIR"))
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, os.path.dirname(DOC)))
        os.makedirs(os.path.join(self.repo, "scripts"))
        shutil.copy(SCRIPT, os.path.join(self.repo, "scripts"))
        self.path = os.path.join(self.repo, DOC)
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(DOC_BODY)
        run(["git", "init", "-q"], self.repo)
        run(["git", "config", "user.email", "t@example.invalid"], self.repo)
        run(["git", "config", "user.name", "t"], self.repo)
        run(["git", "add", "-A"], self.repo)
        run(["git", "commit", "-qm", "base"], self.repo)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check(self, base):
        return run([sys.executable, "-I", os.path.join(self.repo, "scripts",
                                                      "check-sop-zero-loss.py"),
                    "--base", base], self.repo)

    def test_untouched_tree_passes(self):
        result = self.check("HEAD")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RESULT PASS", result.stdout)
        self.assertIn("losses=0", result.stdout)

    def test_a_removed_line_fails_and_is_named(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(DOC_BODY.replace("No slide ships without a verified source.\n", ""))
        result = self.check("HEAD")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("losses=1", result.stdout)
        self.assertIn("No slide ships without a verified source.", result.stdout)

    def test_a_moved_line_still_counts(self):
        moved = os.path.join(self.repo, ".claude/skills/signature-presentation/sops/moved.md")
        os.makedirs(os.path.dirname(moved))
        with open(moved, "w", encoding="utf-8") as handle:
            handle.write("No slide ships without a verified source.\n")
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(DOC_BODY.replace("No slide ships without a verified source.\n", ""))
        result = self.check("HEAD")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_an_unreadable_base_never_passes(self):
        result = self.check("no-such-ref")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("RESULT UNREAD", result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
