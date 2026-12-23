#!/usr/bin/env python3
"""F58FU1: helper-deps.py repin keeps a manifest's top-level skillClosures block.

F58 added skillClosures (the ultimate-funnel-ai runtime closure) to
installer-registration/helper-dependencies.json. repin rebuilt the manifest from
a fixed key list and dropped the block; pins-follow.py --bump calls repin. Each
test runs repin with subprocess on a scratch copy; the real manifest is only read.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SCRIPT = os.path.join(ROOT, "installer-registration", "helper-deps.py")
MANIFEST = os.path.join(ROOT, "installer-registration", "helper-dependencies.json")
FIXED_KEYS = ("schema", "unit", "source", "generatedBy", "hash", "install",
              "preflight", "pinGuard")


def _load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _dump(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")


def _repin(manifest_path, tmp):
    home = os.path.join(tmp, "home")
    os.makedirs(home, exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDE_CONFIG_DIR", "DISPLAY")}
    env["HOME"] = home
    return subprocess.run(
        [sys.executable, "-I", "-B", SCRIPT, "repin", "--manifest", manifest_path],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


class RepinKeepsSkillClosures(unittest.TestCase):
    def setUp(self):
        self.real = _load(MANIFEST)
        self.tmp = tempfile.TemporaryDirectory(prefix="f58fu1-")
        self.addCleanup(self.tmp.cleanup)

    def _repin_copy(self, manifest):
        path = os.path.join(self.tmp.name, "helper-dependencies.copy.json")
        _dump(path, manifest)
        done = _repin(path, self.tmp.name)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return _load(path)

    def test_repin_keeps_the_skill_closures_block(self):
        self.assertIn("skillClosures", self.real,
                      "the real manifest carries F58's skillClosures block")
        rewritten = self._repin_copy(self.real)
        self.assertIn("skillClosures", rewritten,
                      "repin must keep the top-level skillClosures block")
        self.assertEqual(rewritten["skillClosures"], self.real["skillClosures"])
        for key in FIXED_KEYS:
            self.assertEqual(rewritten[key], self.real[key], key)
        self.assertRegex(rewritten["generatedAt"],
                         r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_repin_without_skill_closures_adds_none(self):
        manifest = {k: v for k, v in self.real.items() if k != "skillClosures"}
        rewritten = self._repin_copy(manifest)
        self.assertNotIn("skillClosures", rewritten,
                         "repin must not invent skillClosures")

    def test_repin_helpers_list_matches_the_real_manifest(self):
        rewritten = self._repin_copy(self.real)
        got = [h["name"] for h in rewritten["helpers"]]
        want = [h["name"] for h in self.real["helpers"]]
        self.assertEqual(len(got), len(want))
        self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main(verbosity=2)
