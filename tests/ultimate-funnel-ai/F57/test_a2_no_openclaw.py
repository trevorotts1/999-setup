"""F57-A2: the pack has no OpenClaw directory dependency and assumes no browser extension."""
import json
import re
import unittest

import support as S

TOKENS = re.compile(r"\.openclaw|openclaw\.json|OC_ROOT|OPENCLAW_ROOT|OPENCLAW_SKILLS|OPENCLAW_SHARED|OPENCLAW_HOME|OPENCLAW_DIR|clawd/secrets", re.I)
EXTENSION = re.compile(r"chrome\s+extension|openclaw browser|openclaw_browser_adapter", re.I)


class NoOpenClaw(unittest.TestCase):
    def test_a2_no_runtime_file_names_an_openclaw_folder(self):
        bad = []
        for path in S.runtime_sources():
            for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if TOKENS.search(line):
                    bad.append(f"{path.relative_to(S.ROOT)}:{number}")
        self.assertEqual([], bad)

    def test_a2_no_runtime_file_assumes_a_browser_extension(self):
        bad = []
        for path in S.runtime_sources():
            for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if EXTENSION.search(line):
                    bad.append(f"{path.relative_to(S.ROOT)}:{number}")
        self.assertEqual([], bad)

    def test_a2_the_other_machines_host_is_not_shipped_and_the_pack_stays_in_the_install(self):
        self.assertFalse((S.ENGINE / "ufa/adapters/access/host.py").exists(), "F57 ships its own host, not the OpenClaw one")
        manifest = json.loads((S.STANDALONE / "pack-manifest.json").read_text())
        self.assertFalse([p for p in manifest["files"] if "openclaw" in p.lower()], "the pack manifest names no OpenClaw path")
        self.assertFalse([p for p in manifest["needs"].values() if "openclaw" in p["path"].lower()])
        self.assertEqual("onboarding, 86-ultimate-funnel-ai", manifest["engine"]["source"])

    def test_a2_the_host_reads_no_machine_folder(self):
        host_src = (S.STANDALONE / "nine_host.py").read_text()
        for token in ("~/.openclaw", "/data/", "OC_ROOT", "openclaw.json"):
            self.assertNotIn(token, host_src)
        self.assertIn("SECRETS_ENV", host_src)


if __name__ == "__main__":
    unittest.main()
