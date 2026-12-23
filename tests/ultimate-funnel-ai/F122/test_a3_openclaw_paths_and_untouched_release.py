"""F122-A3 — no path into an OpenClaw folder, and no bundle, digest or release-pin change."""
from __future__ import annotations

import ast
import builtins
import json
import os
import tempfile
import unittest
from unittest import mock

from support import ROOT, STUDIO_DIR, TEST_DIR, StandInForwarder, session_for

ALLOWED_IMPORTS = {
    "__future__", "argparse", "dataclasses", "hashlib", "http", "json", "os", "re", "socket", "sys",
    "typing", "urllib",
}
UNTOUCHED_NAMES = (
    "CONTROL", "installer-registration", "bundle-digests", "bundled-skills",
    "bundled-components", "release-pin", "helper-dependencies",
)


def piece_files():
    files = sorted(path for path in STUDIO_DIR.rglob("*") if path.is_file())
    files.extend(sorted(path for path in TEST_DIR.rglob("*") if path.is_file()))
    return files


class TestNoOpenClawPathAndNoReleaseEdits(unittest.TestCase):
    def test_no_piece_file_names_an_openclaw_folder_a_home_path_or_another_install(self):
        home_paths = ("." + "openclaw", "~/" + "clawd", "/" + "openclaw", "/" + "Users/", "/" + "Volumes/")
        for path in piece_files():
            text = path.read_text(encoding="utf-8")
            for forbidden in home_paths:
                self.assertNotIn(forbidden, text, f"{path.name} must not name {forbidden!r}")
        studio_only = ("MISSION_CONTROL_URL", "OWNER_APPROVAL_STATE_DIR")
        for path in sorted(STUDIO_DIR.rglob("*")):
            if path.is_file():
                text = path.read_text(encoding="utf-8")
                for forbidden in studio_only:
                    self.assertNotIn(forbidden, text, f"{path.name} must not name {forbidden!r}")

    def test_studio_code_reads_no_file_writes_no_file_and_imports_only_the_standard_library(self):
        studio_py = sorted(STUDIO_DIR.glob("*.py"))
        self.assertTrue(studio_py)
        for path in studio_py:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertIn(alias.name.split(".")[0], ALLOWED_IMPORTS, f"{path.name} imports {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    if node.level:
                        self.assertEqual(node.module, "door", f"{path.name} relative import is only .door")
                    else:
                        self.assertIn((node.module or "").split(".")[0], ALLOWED_IMPORTS,
                                      f"{path.name} imports {node.module}")
            for forbidden in ("expanduser", "Path.home", "sqlite3", "subprocess", "os.system", "popen"):
                self.assertNotIn(forbidden, path.read_text(encoding="utf-8"))

        forwarder = StandInForwarder()
        session = session_for(forwarder)
        tmp_parent = os.environ.get("TMPDIR") or None
        with tempfile.TemporaryDirectory(dir=tmp_parent) as folder:
            previous = os.getcwd()
            os.chdir(folder)
            try:
                with mock.patch.object(builtins, "open", side_effect=AssertionError("a file was opened")):
                    opened = session.route("open my funnel app", request_key="req-no-open")
                    built = session.route("have the app build that page", request_key="req-no-open-2", words="Build it.")
                    status = session.read_status(request_key="req-no-open-3", run_id="run-a")
                entries = os.listdir(folder)
            finally:
                os.chdir(previous)
        self.assertEqual((opened["state"], built["state"], status["state"]), ("done", "done", "done"))
        self.assertEqual(entries, [])
        self.assertTrue(forwarder.requests)

    def test_studio_piece_names_no_bundle_digest_release_pin_or_registration_file(self):
        for path in sorted(STUDIO_DIR.rglob("*")):
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            for name in UNTOUCHED_NAMES:
                self.assertNotIn(name, text, f"{path.name} must not name {name!r}")

    def test_release_pin_and_bundle_files_still_hold_their_existing_shape(self):
        pin = json.loads((ROOT / "CONTROL" / "release-pin.json").read_text(encoding="utf-8"))
        self.assertEqual(pin["schema"], "blackceo.n999.release-pin/1")
        self.assertEqual(pin["skill_count"], 24)
        self.assertIn("ultimate-funnel-ai", pin["skills"])
        skills = [line.strip() for line in (ROOT / "CONTROL" / "bundled-skills.txt").read_text(encoding="utf-8").splitlines()
                  if line.strip() and not line.strip().startswith("#")]
        self.assertEqual(len(skills), 24)
        self.assertIn("ultimate-funnel-ai", skills)
        digests = json.loads((ROOT / "CONTROL" / "bundle-digests.json").read_text(encoding="utf-8"))
        self.assertIsInstance(digests, dict)


if __name__ == "__main__":
    unittest.main(verbosity=2)
