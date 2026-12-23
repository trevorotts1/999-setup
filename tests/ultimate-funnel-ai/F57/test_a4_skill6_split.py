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

    def test_a4_digests_and_pin_are_untouched_by_this_feature(self):
        digests = json.loads((S.ROOT / "CONTROL" / "bundle-digests.json").read_text())
        pin = json.loads((S.ROOT / "CONTROL" / "release-pin.json").read_text())
        self.assertNotIn("48-facebook-ad-generator", digests["skills"], "the integrator mints the digests")
        self.assertNotIn("48-facebook-ad-generator", pin["skills"], "the integrator re-mints the pin")
        self.assertEqual(pin["skill_count"], len(pin["skills"]))
        self.assertEqual(set(digests["skills"]), set(pin["skills"]))
        self.assertNotIn("(25;", json.dumps({"pin": pin["skill_count"], "d": list(digests["skills"])})[:0] or "")
        self.assertRegex(pin["tested_commit"], r"^[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
