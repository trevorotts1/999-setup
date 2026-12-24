"""F57-A4: 999's Skill 6 carries the same split operations and page-path repairs; its offline tests pass here."""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import support as S

RECIPES = S.SKILL6 / "tools" / "playwright_recipes"
SPLIT_TESTS = ("test_split_variant_native.py", "test_split_variant_allocation.py", "test_split_finish.py",
               "test_split_stats.py", "test_slow_screen.py")
F57_BASE = "8262ed6b0b291932b53b55222e1ec2e82fe965ba"
F57_HEAD = "8b7f67114e4d073bba9ae3839b15710b26411fe1"


class SkillSixSplit(unittest.TestCase):
    def test_a4_the_same_split_operations_are_here(self):
        for name in ("split_variant.py", "split_finish.py", "split_stats.py", "test_split_finish.py", "test_split_stats.py",
                     "test_split_variant_native.py", "test_split_variant_allocation.py", "catalog.json", "recipe_cli.py",
                     "skill6_playwright.py", "intake.py"):
            self.assertTrue((RECIPES / name).is_file(), name)
        self.assertTrue((S.SKILL6 / "tools" / "ghl_split_variant.py").is_file())
        self.assertTrue((S.SKILL6 / "tests" / "test_ghl_split_variant.py").is_file())
        catalog = json.dumps(json.loads((RECIPES / "catalog.json").read_text()))
        for operation in ("funnels.split_variant", "funnels.split_finish", "funnels.split_stats", "09_create_split_variant"):
            self.assertIn(operation, catalog)

    def test_a4_the_four_page_path_repairs_are_here(self):
        intake = (RECIPES / "intake.py").read_text()
        self.assertIn("plain_names", intake, "F42-A9: the plain-names option is in the intake file")
        runner = (RECIPES / "skill6_playwright.py").read_text()
        self.assertIn("class Stop", runner)
        for wait in ('waited("save-before-seo"', 'waited("save-seo"', 'waited("preview-metadata"'):
            self.assertIn(wait, runner, "F42-A10: the named waits of the search-engine step")
        self.assertIn("timeout=45000", runner, "F42-A4: the two early waits")
        self.assertTrue((RECIPES / "test_slow_screen.py").is_file(), "the slow-screen tests are here")

    def test_a4_its_offline_split_and_slow_screen_tests_pass(self):
        home = S.scratch("f57-a4-")
        self.addCleanup(shutil.rmtree, home, True)
        env = S.clean_env(home)
        env["HOME"] = str(home)
        for name in SPLIT_TESTS:
            with self.subTest(test=name):
                done = subprocess.run([sys.executable, "-B", name], cwd=str(RECIPES), env=env,
                                      capture_output=True, text=True, timeout=300)
                self.assertEqual(0, done.returncode, done.stderr[-2000:])
                self.assertIn("OK", done.stderr.splitlines()[-1] if done.stderr.splitlines() else done.stdout[-200:])
        with open(S.SKILL6 / "tests" / "test_ghl_split_variant.py", encoding="utf-8") as handle:
            compile(handle.read(), "test_ghl_split_variant.py", "exec")

    def git_diff_paths(self, base, head):
        done = subprocess.run(["git", "-C", str(S.ROOT), "diff", "--name-only", base + ".." + head],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(0, done.returncode, done.stderr)
        return set(done.stdout.splitlines())

    def test_a4_digests_and_pin_are_untouched_by_this_feature(self):
        f57_diff = self.git_diff_paths(F57_BASE, F57_HEAD)
        for untouched in ("CONTROL/bundle-digests.json", "CONTROL/release-pin.json"):
            self.assertNotIn(untouched, f57_diff, "F57-A4: the digests and the pin are untouched in F57's own diff")
        digests = json.loads((S.ROOT / "CONTROL" / "bundle-digests.json").read_text())
        pin = json.loads((S.ROOT / "CONTROL" / "release-pin.json").read_text())
        self.assertEqual(set(digests["skills"]), set(pin["skills"]), "the digests and the pin list the same skills")
        self.assertEqual(pin["skill_count"], len(pin["skills"]))
        self.assertRegex(pin["tested_commit"], r"^[0-9a-f]{40}$")
        for name, row in pin["skills"].items():
            self.assertEqual(row["digest"], "sha256:" + digests["skills"][name]["digest"], name)
            self.assertEqual(row["version"], digests["skills"][name]["version"], name)


if __name__ == "__main__":
    unittest.main()
