"""N01-A1: with an empty home folder and no OpenClaw folder, the helper makes a
caf command that starts 999's own copy of Skill 44 (proven with a scratch home).
"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import unittest

import n01_support as support


class EmptyHomeMakesCaf(unittest.TestCase):
    def setUp(self):
        self.tmp, self.home = support.scratch_home()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.target = self.home / ".local" / "bin" / "caf"

    def test_a1_empty_home_makes_caf_starting_999_skill44(self):
        self.assertEqual(support.snapshot(self.home), {}, "the scratch home starts empty")
        self.assertFalse((self.home / ".openclaw").exists(), "no OpenClaw folder exists")

        result = support.run_helper([], self.home)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("INSTALLED", result.stdout)
        self.assertIn(str(self.target), result.stdout)
        self.assertTrue(self.target.is_file(), "caf was not written into the scratch home")
        self.assertFalse(self.target.is_symlink())
        self.assertTrue(self.target.stat().st_mode & 0o111, "caf is not executable")

        content = self.target.read_text(encoding="utf-8")
        self.assertIn(str(support.SKILL44_CAF), content)
        self.assertIn("exec bash", content)
        self.assertNotIn("openclaw", content.lower())

        self.assertTrue(support.SKILL44_CAF.is_file(), "999's own copy of Skill 44 is present")
        real = os.path.realpath(str(support.SKILL44_CAF))
        self.assertTrue(real.startswith(os.path.realpath(str(support.ROOT))),
                        "the copy started is 999's own, inside this repository")
        self.assertFalse(support.load_helper_module().openclaw_component(support.SKILL44_CAF))

        parsed = subprocess.run([support.bash_path(), "-n", str(self.target)],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(parsed.returncode, 0, parsed.stderr)

        # It starts 999's own Skill 44 caf: that script's own no-key line comes back.
        ran = support.run_caf_command(self.target, self.home)
        self.assertEqual(ran.returncode, 1)
        self.assertIn(support.SKILL44_NO_KEY, ran.stderr)
        self.assertNotIn("openclaw", (ran.stdout + ran.stderr).lower())

        # The same command by its bare name, once the scratch bin folder is on PATH.
        bindir = str(self.target.parent)
        by_name = support.run_caf_command("caf", self.home, [bindir, "/usr/bin", "/bin"])
        self.assertEqual(by_name.returncode, 1)
        self.assertIn(support.SKILL44_NO_KEY, by_name.stderr)

    def test_a1_mac_and_linux_both_make_the_posix_command(self):
        contents = []
        for platform in ("macos", "linux"):
            tmp, home = support.scratch_home()
            self.addCleanup(shutil.rmtree, str(tmp), True)
            result = support.run_helper(["--platform", platform], home)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            target = home / ".local" / "bin" / "caf"
            self.assertTrue(target.is_file(), platform)
            contents.append(target.read_text(encoding="utf-8"))
        self.assertEqual(contents[0], contents[1])
        self.assertIn(str(support.SKILL44_CAF), contents[0])

    def test_a1_installed_999_copy_is_used_first_and_repo_copy_is_the_fallback(self):
        installed = (self.home / ".claude" / "skills" / "convert-and-flow-operator"
                     / "tools" / "engine" / "caf")
        installed.parent.mkdir(parents=True)
        shutil.copyfile(str(support.SKILL44_CAF), str(installed))

        result = support.run_helper([], self.home)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        content = self.target.read_text(encoding="utf-8")
        self.assertIn(str(installed), content)
        self.assertNotIn(str(support.SKILL44_CAF), content)

        # Once the installed copy is gone the old wrapper is broken; --replace-broken
        # re-points it at the repository copy.
        installed.unlink()
        broken = support.run_helper([], self.home)
        self.assertEqual(broken.returncode, 3, broken.stdout + broken.stderr)
        self.assertIn("BROKEN", broken.stdout)
        repaired = support.run_helper(["--replace-broken"], self.home)
        self.assertEqual(repaired.returncode, 0, repaired.stdout + repaired.stderr)
        self.assertIn(str(support.SKILL44_CAF), self.target.read_text(encoding="utf-8"))
        ran = support.run_caf_command(self.target, self.home)
        self.assertEqual(ran.returncode, 1)
        self.assertIn(support.SKILL44_NO_KEY, ran.stderr)

    def test_a1_an_openclaw_skill_copy_is_never_used(self):
        real_openclaw_caf = (self.home / ".openclaw" / "skills" / "convert-and-flow-operator"
                             / "tools" / "engine" / "caf")
        real_openclaw_caf.parent.mkdir(parents=True)
        shutil.copyfile(str(support.SKILL44_CAF), str(real_openclaw_caf))
        link = self.home / ".claude" / "skills" / "convert-and-flow-operator"
        link.parent.mkdir(parents=True)
        link.symlink_to(self.home / ".openclaw" / "skills" / "convert-and-flow-operator")

        result = support.run_helper([], self.home)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        content = self.target.read_text(encoding="utf-8")
        self.assertNotIn(str(self.home / ".openclaw"), content)
        self.assertIn(str(support.SKILL44_CAF), content)

    def test_a1_refuses_and_says_so_when_only_an_openclaw_copy_exists(self):
        module = support.load_helper_module()
        openclaw = self.home / ".openclaw" / "skills" / "convert-and-flow-operator" / "tools" / "engine" / "caf"
        openclaw.parent.mkdir(parents=True)
        openclaw.write_text("#!/bin/sh\necho openclaw\n", encoding="utf-8")

        original = module.skill_candidates
        module.skill_candidates = lambda home, env: [openclaw]
        try:
            skill, rejected = module.find_skill_caf(self.home, {})
        finally:
            module.skill_candidates = original
        self.assertIsNone(skill)
        self.assertEqual(rejected, [str(openclaw)])

        original_find = module.find_skill_caf
        module.find_skill_caf = lambda home, env: (None, [str(openclaw)])
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = module.main([], env=support.clean_env(self.home))
        finally:
            module.find_skill_caf = original_find
        self.assertEqual(code, 1)
        text = out.getvalue()
        self.assertIn("refused a Skill 44 copy inside an OpenClaw folder", text)
        self.assertIn(str(openclaw), text)
        self.assertFalse(self.target.exists(), "nothing was written on the failure path")


if __name__ == "__main__":
    unittest.main(verbosity=2)
