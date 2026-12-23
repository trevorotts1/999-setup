"""F57-A6: one pack definition, a manifest listing every file with its digest; a mismatch is refused."""
import importlib.util
import json
import shutil
import sys
import unittest
from pathlib import Path

import support as S


def load_pack():
    if "f57_pack" not in sys.modules:
        spec = importlib.util.spec_from_file_location("f57_pack", S.STANDALONE / "pack.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    return sys.modules["f57_pack"]


class PackManifest(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((S.STANDALONE / "pack-manifest.json").read_text())

    def test_a6_the_manifest_lists_every_file_with_its_digest(self):
        pack = load_pack()
        self.assertEqual("blackceo.ultimate-funnel-pack/1", self.manifest["schema"])
        self.assertEqual(self.manifest, pack.build())
        self.assertEqual([], pack.problems())
        files = self.manifest["files"]
        self.assertIn(".claude/skills/ultimate-funnel-ai/standalone/cli.py", files)
        self.assertIn(".claude/skills/ultimate-funnel-ai/standalone/nine_host.py", files)
        self.assertIn(".claude/skills/ultimate-funnel-ai/owner/approvals.py", files)
        self.assertIn(".claude/skills/ultimate-funnel-ai/schedule/cli.py", files)
        self.assertIn("installer-registration/caf/install_caf.py", files)
        self.assertIn(".claude/skills/48-facebook-ad-generator/SKILL.md", files)
        self.assertIn(".claude/skills/ultimate-funnel-ai/standalone/engine/86-ultimate-funnel-ai/ufa/core/contracts/interfaces.py", files)
        self.assertIn(".claude/skills/ultimate-funnel-ai/standalone/helpers/45-design-intelligence-library/scripts/diu_validator.py", files)
        self.assertNotIn("ultimate-funnel-ai/standalone/pack-manifest.json", {p.split("standalone/")[-1] for p in files if "pack-manifest" in p})
        canon = pack.canon()
        for path, digest in files.items():
            self.assertEqual(canon.file_digest(S.ROOT / path), digest, path)
        self.assertEqual(len(files), sum(1 for p in files if (S.ROOT / p).is_file()))
        self.assertRegex(self.manifest["engine"]["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(10, len(self.manifest["needs"]))
        for need in self.manifest["needs"].values():
            self.assertRegex(need["tree"], r"^[0-9a-f]{64}$")

    def test_a6_the_manifest_names_no_openclaw_path(self):
        text = json.dumps(self.manifest)
        self.assertNotIn("openclaw", text.lower())
        self.assertNotIn("/users/", text.lower())
        self.assertNotIn("/volumes/", text.lower())

    def test_a6_a_file_that_does_not_match_is_refused_before_anything_is_copied(self):
        pack = load_pack()
        keep = (pack.ROOT, pack.MANIFEST, pack.NEEDS)
        self.addCleanup(lambda: (setattr(pack, "ROOT", keep[0]), setattr(pack, "MANIFEST", keep[1]), setattr(pack, "NEEDS", keep[2])))
        tmp = S.scratch("f57-pack-")
        self.addCleanup(shutil.rmtree, tmp, True)
        for base in (".claude/skills/ultimate-funnel-ai", ".claude/skills/48-facebook-ad-generator", "installer-registration/caf"):
            shutil.copytree(S.ROOT / base, tmp / base, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        pack.ROOT, pack.NEEDS = tmp, {}
        pack.MANIFEST = tmp / ".claude/skills/ultimate-funnel-ai/standalone/pack-manifest.json"
        self.assertEqual(0, pack.main(["build"]))
        self.assertEqual(0, pack.main(["check"]))
        tampered = tmp / ".claude/skills/ultimate-funnel-ai/standalone/GUIDE.md"
        tampered.write_text(tampered.read_text() + "one word more\n")
        home, root = tmp / "home", tmp / "root"
        home.mkdir(); root.mkdir()
        self.assertEqual(1, pack.main(["install", "--home", str(home), "--config-root", str(root)]))
        self.assertFalse((root / "skills").exists(), "nothing was copied")
        self.assertEqual([], list(home.rglob("caf")))
        self.assertIn("does not match its digest: .claude/skills/ultimate-funnel-ai/standalone/GUIDE.md", pack.problems())
        tampered.unlink()
        self.assertIn("missing: .claude/skills/ultimate-funnel-ai/standalone/GUIDE.md", pack.problems())
        (tmp / "extra.txt").write_text("x")
        tampered.write_text((S.STANDALONE / "GUIDE.md").read_text())
        (tmp / "installer-registration/caf/extra.txt").write_text("x")
        self.assertIn("not in the pack definition: installer-registration/caf/extra.txt", pack.problems())


if __name__ == "__main__":
    unittest.main()
