"""INT1FU7-A1/A3/A4/A5/A6: the real macOS installer step for the standalone pack and the
caf helper, taken out of setup-macos.sh verbatim and run for real in a scratch home.
The skills are linked by the installer's own link_skills_into_root; the pack is the real
pack.py; the caf is the real installer-registration/caf/install_caf.py. No stand-in.
The whole installer is never run: the real home is never touched."""
from __future__ import annotations

import os
import re
import shutil
import sys
import unittest
from pathlib import Path

import int1fu7_support as S


class MacStepInAScratchHome(unittest.TestCase):
    """Link the bundled skills the way setup-macos.sh does, then run its exact pack step."""

    @classmethod
    def setUpClass(cls):
        cls.base = S.scratch("int1fu7-mac-")
        cls.home = cls.base / "home"
        cls.home.mkdir()
        cls.wrapper = S.write_wrapper(cls.base)
        cls.claude = cls.home / ".claude"
        cls.skills = cls.claude / "skills"
        cls.data = cls.base / "data"
        cls.link = S.link_into_root(cls.wrapper, cls.claude, cls.home)
        cls.step = S.run_pack_step(cls.wrapper, cls.skills, cls.home) if cls.link.returncode == 0 else None

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, True)

    def assertStepOk(self):
        self.assertEqual(0, self.link.returncode, self.link.stdout[-2000:] + self.link.stderr[-2000:])
        self.assertIsNotNone(self.step, "the step ran")
        self.assertEqual(0, self.step.returncode, self.step.stdout[-3000:] + self.step.stderr[-3000:])

    def test_a1_the_step_installs_the_pack_and_the_caf_helper_into_the_scratch_home(self):
        self.assertStepOk()
        self.assertIn("standalone pack: OK", self.step.stderr)
        self.assertIn("[standalone-pack] copied: 07-kie-setup", self.step.stderr,
                      "pack.py's own output reaches the person")
        caf = self.home / ".local" / "bin" / "caf"
        self.assertIn("[standalone-pack] INSTALLED " + str(caf), self.step.stderr)
        for name in ("07-kie-setup", "46-kie-callback-relay", "66-kie-image", "74-kie-live-adapter", "shared-utils"):
            self.assertTrue((self.skills / name).is_dir(), "helper skill installed beside the pack: " + name)
        self.assertTrue((self.skills / "07-kie-setup" / "SKILL.md").is_file())
        self.assertTrue(caf.is_file() and os.access(str(caf), os.X_OK), "caf is installed and executable")
        content = caf.read_text(encoding="utf-8")
        self.assertIn(str(self.skills / "convert-and-flow-operator" / "tools" / "engine" / "caf"), content)
        self.assertNotIn("openclaw", content.lower())
        # caf starts 999's own copy of Skill 44: that script's own no-key line comes back.
        ran = S.run([str(caf)], home=self.home, extra={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})
        self.assertEqual(1, ran.returncode, ran.stdout + ran.stderr)
        self.assertIn(S.SKILL44_NO_KEY, ran.stderr)
        self.assertNotIn("openclaw", (ran.stdout + ran.stderr).lower())

    def test_a5_show_my_campaign_works_from_the_installed_copy(self):
        self.assertStepOk()
        cli = self.skills / "ultimate-funnel-ai" / "standalone" / "cli.py"
        extra = {"UFA_OWNER_DATA_DIR": str(self.data)}
        started = S.run([sys.executable, "-I", "-B", str(cli), "start", "--client-id", "client-a",
                         "--location-id", "location-a", "--location-name", "Example Company",
                         "--offer", "Evening class", "--timezone", "America/New_York", "--currency", "USD"],
                        home=self.home, extra=extra, cwd=self.base)
        self.assertEqual(0, started.returncode, started.stderr[-2000:])
        run_id = re.search(r"Its name here is (\S+)\.", started.stdout).group(1)
        shown = S.run([sys.executable, "-I", "-B", str(cli), "say", "--client-id", "client-a",
                       "--run-id", run_id, "show my campaign"], home=self.home, extra=extra, cwd=self.base)
        self.assertEqual(0, shown.returncode, shown.stderr[-2000:])
        self.assertIn("Evening class", shown.stdout)
        page = re.search(r"Page file: (.+)", shown.stdout).group(1).strip()
        self.assertTrue(Path(page).is_file(), shown.stdout[-800:])
        self.assertTrue(str(Path(page)).startswith(str(self.data)),
                        "the page sits under the install's own data folder")

    def test_a1_when_claude_config_dir_is_set_the_step_uses_the_folder_it_was_given(self):
        base = S.scratch("int1fu7-cfg-")
        self.addCleanup(shutil.rmtree, base, True)
        home, cfg = base / "home", base / "cfg"
        home.mkdir()
        wrapper = S.write_wrapper(base)
        link = S.link_into_root(wrapper, cfg, home)
        self.assertEqual(0, link.returncode, link.stdout[-2000:] + link.stderr[-2000:])
        extra = {"CLAUDE_CONFIG_DIR": str(cfg)}
        step = S.run_mac_function(wrapper, "install_standalone_pack", cfg / "skills", home=home, extra=extra)
        self.assertEqual(0, step.returncode, step.stdout[-3000:] + step.stderr[-3000:])
        caf = home / ".local" / "bin" / "caf"
        self.assertTrue(caf.is_file(), "caf is installed in the scratch home")
        self.assertIn(str(cfg / "skills" / "convert-and-flow-operator" / "tools" / "engine" / "caf"),
                      caf.read_text(encoding="utf-8"))
        self.assertTrue((cfg / "skills" / "07-kie-setup").is_dir())
        self.assertFalse((home / ".claude").exists(), "nothing was written into a fixed .claude folder")


class StepKeepsWhatIsRightAndThePersonsOwnCopy(unittest.TestCase):
    def setUp(self):
        self.base = S.scratch("int1fu7-mac2-")
        self.addCleanup(shutil.rmtree, self.base, True)
        self.home = self.base / "home"
        self.home.mkdir()
        self.skills = self.home / ".claude" / "skills"
        self.wrapper = S.write_wrapper(self.base)

    def test_a4_a_second_run_changes_nothing_that_is_already_right(self):
        link = S.link_into_root(self.wrapper, self.home / ".claude", self.home)
        self.assertEqual(0, link.returncode, link.stdout[-2000:] + link.stderr[-2000:])
        first = S.run_pack_step(self.wrapper, self.skills, self.home)
        self.assertEqual(0, first.returncode, first.stdout[-3000:] + first.stderr[-3000:])
        before = S.snapshot(self.home)
        self.assertIn(".local/bin/caf", before)
        second = S.run_pack_step(self.wrapper, self.skills, self.home)
        self.assertEqual(0, second.returncode, second.stdout[-3000:] + second.stderr[-3000:])
        self.assertIn("LEFT ALONE", second.stderr, "the caf helper leaves a working caf alone and says so")
        self.assertEqual(before, S.snapshot(self.home),
                         "a second run changed bytes, mode, time or inode of something already right")

    def test_a4_a_persons_own_changed_copy_is_kept_as_pack_py_keeps_it(self):
        own = self.skills / "07-kie-setup"
        own.mkdir(parents=True)
        (own / "SKILL.md").write_text("---\nname: 07-kie-setup\n---\nmy own changed copy\n", encoding="utf-8")
        before = S.snapshot(own)
        link = S.link_into_root(self.wrapper, self.home / ".claude", self.home)
        self.assertEqual(0, link.returncode, link.stdout[-2000:] + link.stderr[-2000:])
        step = S.run_pack_step(self.wrapper, self.skills, self.home)
        self.assertEqual(0, step.returncode, step.stdout[-3000:] + step.stderr[-3000:])
        self.assertEqual(before, S.snapshot(own), "the person's own changed copy was left exactly as it was")
        self.assertIn("Kept, because the copy there is not this pack's: 07-kie-setup", step.stderr)
        self.assertIn("differing copy", step.stderr)
        self.assertTrue((self.home / ".local" / "bin" / "caf").is_file(), "everything else was still installed")

    def test_a4_a_box_without_the_skill_folder_skips_the_step_and_writes_nothing(self):
        other = self.skills / "eli5"
        other.mkdir(parents=True)
        (other / "SKILL.md").write_text("---\nname: eli5\n---\n", encoding="utf-8")
        before = S.snapshot(self.home)
        step = S.run_pack_step(self.wrapper, self.skills, self.home)
        self.assertEqual(0, step.returncode, "a missing skill folder is not a failure: "
                         + step.stdout[-2000:] + step.stderr[-2000:])
        self.assertIn("SKIPPED - no ultimate-funnel-ai skill", step.stderr)
        self.assertEqual(before, S.snapshot(self.home), "nothing was written when the skill folder is absent")
        self.assertFalse((self.home / ".local").exists())


class AChangedDigestStopsTheStep(unittest.TestCase):
    def setUp(self):
        self.base = S.scratch("int1fu7-digest-")
        self.addCleanup(shutil.rmtree, self.base, True)
        self.home = self.base / "home"
        self.home.mkdir()
        self.wrapper = S.write_wrapper(self.base)
        self.mini = S.make_mini_checkout(self.base / "checkout")
        self.pack = self.mini / ".claude" / "skills" / "ultimate-funnel-ai" / "standalone" / "pack.py"

    def check_mini(self):
        checked = S.run([sys.executable, "-I", "-B", str(self.pack), "check"], home=self.home, cwd=self.base)
        self.assertEqual(0, checked.returncode, checked.stdout[-2000:] + checked.stderr[-2000:])
        self.assertIn("every file of the pack matches its digest", checked.stdout)

    def test_control_the_mini_checkout_matches_its_manifest_until_one_file_changes(self):
        self.check_mini()

    def test_a1_a_changed_digest_stops_the_step_with_pack_pys_own_message(self):
        self.check_mini()
        changed = ".claude/skills/ultimate-funnel-ai/standalone/GUIDE.md"
        guide = self.mini / changed
        guide.write_text(guide.read_text(encoding="utf-8") + "one line more\n", encoding="utf-8")
        step = S.run_pack_step(self.wrapper, self.mini / ".claude" / "skills", self.home)
        self.assertNotEqual(0, step.returncode, "a changed digest must stop the install")
        text = step.stdout + step.stderr
        self.assertIn("BLOCKER:", step.stderr, "the installer stops the way it stops on any blocker")
        self.assertIn("refused: nothing was installed, because this checkout is not the pack it says it is:", text)
        self.assertIn("does not match its digest: " + changed, text)
        self.assertEqual(1, text.count("does not match its digest:"), "only the changed file is named")
        self.assertFalse((self.home / ".claude").exists(), "nothing was copied after the mismatch")
        self.assertFalse((self.home / ".local").exists(), "no caf was made after the mismatch")


if __name__ == "__main__":
    unittest.main(verbosity=2)
