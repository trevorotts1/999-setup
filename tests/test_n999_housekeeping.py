#!/usr/bin/env python3
"""Housekeeping checks for the four 999 items in Trevor SUP-1796396048(h).

Fable review line 92 / master line 225 name four 999 items; Astra's change
register names the files (CHG-0127, CHG-0128, CHG-0129, CHG-0132, RISK-0011):

  bundle manifest 23 versus 22   -> CONTROL/bundled-components.json
  Skill 85 registration          -> 85-android-sms-system/registration.json
  sync-nine-skills.sh migration  -> scripts/sync-nine-skills.sh --migrate
  release pinning                -> CONTROL/release-pin.json + checker

Run: python3 -I tests/test_n999_housekeeping.py
"""
import json
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as handle:
        return json.load(handle)


def registry_names():
    path = os.path.join(ROOT, "CONTROL", "bundled-skills.txt")
    with open(path, encoding="utf-8") as handle:
        return [
            line.strip()
            for line in handle
            if line.strip() and not line.strip().startswith("#")
        ]


class BundleManifest(unittest.TestCase):
    def test_registry_and_components_agree_on_23(self):
        names = registry_names()
        comps = load("CONTROL/bundled-components.json")
        self.assertEqual(len(names), 23, "the bundled registry is 23 entries")
        self.assertEqual(len(comps["components"]), len(names),
                         "component records must equal the registry count")
        self.assertEqual(set(comps["components"]), set(names),
                         "component records and registry names must match")
        self.assertIn("(23;", comps["generatedBy"])


class Skill85Registration(unittest.TestCase):
    def test_explicit_repo_only_registration(self):
        reg = load("85-android-sms-system/registration.json")
        self.assertEqual(reg["schema"], "blackceo.skill.registration/1")
        self.assertEqual(reg["skill"]["name"], "android-sms-system")
        self.assertEqual(reg["skill"]["number"], "85")
        self.assertEqual(reg["registration"]["bundle_status"], "not-bundled")
        self.assertEqual(reg["registration"]["distribution"], "repo-tree only")
        self.assertNotIn("android-sms-system", registry_names())
        self.assertNotIn("85-android-sms-system", registry_names())
        # The vendored department map is byte-identical to onboarding main
        # (re-vendored by scripts/pins-follow.py --bump); onboarding now lists
        # skill 85 in it. Listing in the map is not bundling: the registry
        # assertions above keep 85 out of CONTROL/bundled-skills.txt.
        mapping = load("23-ai-workforce-blueprint/skill-department-map.json")
        numbers = [row.get("skill") for row in mapping["skills"]]
        slugs = [row.get("slug") for row in mapping["skills"]]
        self.assertIn("85", numbers)
        self.assertIn("android-sms-system", slugs)


class SyncMigrationPath(unittest.TestCase):
    def test_migrate_flag_is_documented(self):
        out = subprocess.run(
            ["bash", os.path.join(ROOT, "scripts", "sync-nine-skills.sh"), "--help"],
            capture_output=True, text=True, check=True,
        ).stdout
        self.assertIn("--migrate", out)
        self.assertIn("backup", out)


class ReleasePinning(unittest.TestCase):
    def test_pin_matches_registry_and_digests(self):
        pin = load("CONTROL/release-pin.json")
        self.assertEqual(pin["schema"], "blackceo.n999.release-pin/1")
        self.assertRegex(pin["tested_commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(pin["skill_count"], 23)
        self.assertEqual(list(pin["skills"].keys()), registry_names())
        self.assertEqual(pin["pin_env"], "NINE_SETUP_REF")

    def test_channel_references_the_pin(self):
        comps = load("CONTROL/bundled-components.json")
        self.assertEqual(comps["channel"]["testedPin"], "CONTROL/release-pin.json")
        self.assertEqual(comps["channel"]["installPolicy"],
                         "install from the tested pin only; never from moving main")

    def test_checker_passes(self):
        result = subprocess.run(
            [sys.executable, "-I", os.path.join(ROOT, "scripts", "check-release-pin.py"), "--check"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS", result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
