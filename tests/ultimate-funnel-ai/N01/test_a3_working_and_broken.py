"""N01-A3: a working caf already on the path is left alone and reported;
a caf that points into a missing OpenClaw folder is reported as broken,
with the one step that repairs it.
"""
from __future__ import annotations

import shutil
import unittest

import n01_support as support


class ExistingCafCommands(unittest.TestCase):
    def setUp(self):
        self.tmp, self.home = support.scratch_home()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.path_dirs = [str(self.bin), "/usr/bin", "/bin"]
        self.target = self.home / ".local" / "bin" / "caf"

    def test_a3_working_caf_on_path_is_left_alone_and_reported(self):
        working = support.make_script(self.bin / "caf")
        before = support.snapshot(self.bin)

        result = support.run_helper([], self.home, path_dirs=self.path_dirs)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("LEFT ALONE " + str(working), result.stdout)
        self.assertIn("already works", result.stdout)
        self.assertIn("nothing written", result.stdout)
        self.assertEqual(before, support.snapshot(self.bin), "the working caf was changed")
        self.assertFalse((self.home / ".local").exists(),
                         "a second caf was written beside a working one")

        checked = support.run_helper(["--check"], self.home, path_dirs=self.path_dirs)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("LEFT ALONE " + str(working), checked.stdout)
        self.assertNotIn("WOULD WRITE", checked.stdout)
        self.assertEqual(before, support.snapshot(self.bin))

    def test_a3_broken_openclaw_symlink_is_reported_with_the_one_repair_step(self):
        self.target.parent.mkdir(parents=True)
        missing = (self.home / ".openclaw" / "skills" / "44-convert-and-flow-operator"
                   / "tools" / "engine" / "caf")
        self.target.symlink_to(missing)
        before = support.snapshot(self.home)

        result = support.run_helper([], self.home)

        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("BROKEN " + str(self.target), result.stdout)
        self.assertIn("OpenClaw", result.stdout)
        self.assertIn("REPAIR:", result.stdout)
        self.assertIn("--replace-broken", result.stdout)
        self.assertIn(str(support.HELPER), result.stdout)
        self.assertEqual(before, support.snapshot(self.home),
                         "a broken caf was touched without --replace-broken")

        repaired = support.run_helper(["--replace-broken"], self.home)
        self.assertEqual(repaired.returncode, 0, repaired.stdout + repaired.stderr)
        self.assertIn("REPAIRED", repaired.stdout)
        self.assertTrue(self.target.is_file())
        self.assertFalse(self.target.is_symlink(), "the broken link itself was replaced")
        self.assertIn(str(support.SKILL44_CAF), self.target.read_text(encoding="utf-8"))
        ran = support.run_caf_command(self.target, self.home)
        self.assertEqual(ran.returncode, 1)
        self.assertIn(support.SKILL44_NO_KEY, ran.stderr)

    def test_a3_broken_openclaw_symlink_on_path_is_repaired_in_place(self):
        on_path = self.bin / "caf"
        missing = (self.tmp / ".openclaw" / "skills" / "44-convert-and-flow-operator"
                   / "tools" / "engine" / "caf")
        on_path.symlink_to(missing)

        result = support.run_helper([], self.home, path_dirs=self.path_dirs)

        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("BROKEN " + str(on_path), result.stdout)
        self.assertIn("OpenClaw", result.stdout)
        self.assertIn("--replace-broken", result.stdout)
        self.assertEqual(str(on_path.readlink()), str(missing), "nothing was written")

        repaired = support.run_helper(["--replace-broken"], self.home, path_dirs=self.path_dirs)
        self.assertEqual(repaired.returncode, 0, repaired.stdout + repaired.stderr)
        self.assertTrue(on_path.is_file())
        self.assertFalse(on_path.is_symlink())
        self.assertIn(str(support.SKILL44_CAF), on_path.read_text(encoding="utf-8"))
        self.assertFalse(self.target.exists(), "only the broken command was replaced")

    def test_a3_broken_openclaw_wrapper_is_reported_and_repaired(self):
        wrapper = support.make_script(
            self.bin / "caf",
            '#!/bin/sh\nexec "$HOME/.openclaw/skills/44-convert-and-flow-operator'
            '/tools/engine/caf" "$@"\n',
        )
        before = support.snapshot(self.bin)

        result = support.run_helper([], self.home, path_dirs=self.path_dirs)

        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("BROKEN " + str(wrapper), result.stdout)
        self.assertIn("missing OpenClaw folder", result.stdout)
        self.assertIn("--replace-broken", result.stdout)
        self.assertEqual(before, support.snapshot(self.bin))

        repaired = support.run_helper(["--replace-broken"], self.home, path_dirs=self.path_dirs)
        self.assertEqual(repaired.returncode, 0, repaired.stdout + repaired.stderr)
        self.assertIn(str(support.SKILL44_CAF), wrapper.read_text(encoding="utf-8"))

    def test_a3_wrapper_into_an_existing_openclaw_folder_still_works_and_is_left_alone(self):
        openclaw_caf = support.make_script(
            self.home / ".openclaw" / "skills" / "44-convert-and-flow-operator"
            / "tools" / "engine" / "caf",
            "#!/bin/sh\necho openclaw-caf-ok\n",
        )
        wrapper = support.make_script(
            self.bin / "caf",
            '#!/bin/sh\nexec "$HOME/.openclaw/skills/44-convert-and-flow-operator'
            '/tools/engine/caf" "$@"\n',
        )
        self.assertTrue(openclaw_caf.is_file())
        before = support.snapshot(self.bin)

        result = support.run_helper([], self.home, path_dirs=self.path_dirs)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("LEFT ALONE " + str(wrapper), result.stdout)
        self.assertEqual(before, support.snapshot(self.bin))
        self.assertFalse((self.home / ".local").exists())

    def test_a3_broken_symlink_without_openclaw_is_reported_with_repair_step(self):
        self.target.parent.mkdir(parents=True)
        self.target.symlink_to(self.tmp / "gone")
        before = support.snapshot(self.home)

        result = support.run_helper([], self.home)

        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("BROKEN " + str(self.target), result.stdout)
        self.assertIn("--replace-broken", result.stdout)
        self.assertEqual(before, support.snapshot(self.home))

        repaired = support.run_helper(["--replace-broken"], self.home)
        self.assertEqual(repaired.returncode, 0, repaired.stdout + repaired.stderr)
        self.assertTrue(self.target.is_file())
        self.assertIn(str(support.SKILL44_CAF), self.target.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
