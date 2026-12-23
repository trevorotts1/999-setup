"""N01-A2: check mode writes nothing and names each file it would write;
a second real run changes nothing.
"""
from __future__ import annotations

import shutil
import unittest

import n01_support as support


class CheckAndSecondRun(unittest.TestCase):
    def setUp(self):
        self.tmp, self.home = support.scratch_home()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.target = self.home / ".local" / "bin" / "caf"

    def test_a2_check_mode_writes_nothing_and_names_each_file(self):
        result = support.run_helper(["--check"], self.home)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("WOULD WRITE " + str(self.target), result.stdout)
        self.assertIn("nothing written", result.stdout)
        self.assertEqual(support.snapshot(self.home), {},
                         "check mode created a file or folder in the scratch home")
        self.assertFalse((self.home / ".local").exists())
        self.assertFalse(self.target.exists())

    def test_a2_second_real_run_changes_nothing(self):
        first = support.run_helper([], self.home)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("INSTALLED " + str(self.target), first.stdout)
        after_first = support.snapshot(self.home)
        self.assertIn(".local/bin/caf", after_first)

        second = support.run_helper([], self.home)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("LEFT ALONE", second.stdout)
        self.assertIn(str(self.target), second.stdout)
        self.assertNotIn("WOULD WRITE", second.stdout)
        after_second = support.snapshot(self.home)
        self.assertEqual(after_first, after_second,
                         "a second real run changed bytes, mode, time or inode")
        self.assertEqual(sorted(after_second), [".local", ".local/bin", ".local/bin/caf"],
                         "no temporary or extra files were left behind")

        # Check mode after the real run still writes nothing and names no file to write.
        checked = support.run_helper(["--check"], self.home)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertNotIn("WOULD WRITE", checked.stdout)
        self.assertIn("LEFT ALONE", checked.stdout)
        self.assertIn("nothing written", checked.stdout)
        self.assertEqual(after_second, support.snapshot(self.home))

    def test_a2_check_mode_with_a_broken_caf_writes_nothing(self):
        self.target.parent.mkdir(parents=True)
        self.target.symlink_to(self.home / ".openclaw" / "skills" / "44-convert-and-flow-operator"
                               / "tools" / "engine" / "caf")
        before = support.snapshot(self.home)

        result = support.run_helper(["--check"], self.home)

        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("BROKEN", result.stdout)
        self.assertIn("WOULD REPLACE " + str(self.target), result.stdout)
        self.assertIn("nothing written", result.stdout)
        self.assertEqual(before, support.snapshot(self.home),
                         "check mode changed a broken caf")


if __name__ == "__main__":
    unittest.main(verbosity=2)
