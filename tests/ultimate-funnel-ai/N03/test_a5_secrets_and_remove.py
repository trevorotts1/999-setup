"""N03-A5: the job file names no secret and no OpenClaw path; remove takes away exactly what was registered."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from n03_support import (
    CLIENT, CLIENT_B, OWNED_SOURCE_FILES, OWNER_ID, TEST_FILES, T0, World, approve, at, files_under,
    snapshot,
)
from owner import shapes
from schedule import core, jobs


class A5Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.world = World(self._tmp.name)
        self.tmp = self.world.tmp
        self.home = self.world.home
        self.data = self.world.data
        self.script = self.world.script

    def tearDown(self):
        self._tmp.cleanup()

    def register(self, approval_id, *, client_id=CLIENT, **over):
        kwargs = dict(home=self.home, data_dir=self.data, platform_name="darwin",
                      tick_script=self.script, python=sys.executable, now=at(T0), owner_id=OWNER_ID)
        kwargs.update(over)
        return core.register(client_id, approval_id, **kwargs)


class TestNoSecretNoOpenClawInJob(A5Base):
    def test_job_text_carries_no_secret_and_no_openclaw_path(self):
        asked, approved, own, reg = self.world.register()
        plist = Path(reg["files"][0]).read_text(encoding="utf-8")
        self.assertEqual(jobs.text_problems(plist), [])
        lowered = plist.lower()
        for forbidden in ("open" + "claw", ".open" + "claw", "token", "secret", "password", "sk-"):
            self.assertNotIn(forbidden, lowered)
        self.assertIn("--client-id", plist)

        linux = core.register(CLIENT, approved["approval_id"], home=self.home, data_dir=self.data,
                              platform_name="linux", tick_script=self.script, python=sys.executable,
                              now=at(T0), owner_id=OWNER_ID)
        for path in linux["files"]:
            text = Path(path).read_text(encoding="utf-8")
            self.assertEqual(jobs.text_problems(text), [])
            self.assertNotIn("open" + "claw", text.lower())
            self.assertNotIn("token", text.lower())
            self.assertNotIn("secret", text.lower())

    def test_text_problems_finds_secret_values_and_openclaw_paths_without_echoing_them(self):
        self.assertEqual(jobs.text_problems("Label com.blackceo.checks; StartInterval 900"), [])
        secret = "sk-" + "A" * 24
        self.assertEqual(jobs.text_problems("tick " + secret), ["a secret value"])
        self.assertEqual(jobs.text_problems("TOKEN=abc123"), ["a secret value"])
        self.assertEqual(jobs.text_problems("API_KEY:xyz"), ["a secret value"])
        self.assertEqual(jobs.text_problems("path ~/.open" + "claw/tick.py"), ["an OpenClaw path"])

        with self.assertRaises(shapes.Refusal) as caught:
            jobs.check_job_text([{"kind": "file", "path": "x", "text": "TOKEN=supersecret123"}])
        self.assertIn("secret value", str(caught.exception))
        self.assertNotIn("supersecret123", str(caught.exception))

    def test_register_refuses_a_job_that_would_name_a_secret_or_an_openclaw_path_and_writes_nothing(self):
        asked, approved, own = self.world.approve()
        secret_component = "sk-" + "B" * 24
        for bad_tick, word in ((self.tmp / secret_component / "tick.py", "secret value"),
                               (self.tmp / (".open" + "claw") / "tick.py", "OpenClaw path")):
            with self.subTest(word=word):
                with self.assertRaises(shapes.Refusal) as caught:
                    self.register(approved["approval_id"], tick_script=str(bad_tick))
                self.assertIn(word, str(caught.exception))
                self.assertNotIn(secret_component, str(caught.exception))
                self.assertNotIn(".open" + "claw", str(caught.exception))
                self.assertEqual(files_under(self.home), [])
                self.assertFalse(core.state_path(self.data).exists())

    def test_no_owned_file_or_test_names_an_operator_path_or_an_openclaw_folder(self):
        for path in OWNED_SOURCE_FILES:
            text = path.read_text(encoding="utf-8")
            for forbidden in ("." + "open" + "claw", "/" + "Users/", "/" + "Volumes/",
                              "command" + "-center", "MISSION_CONTROL_URL", "MC_API_TOKEN"):
                self.assertNotIn(forbidden, text, f"{path.name} must not name {forbidden}")
        for path in TEST_FILES:
            text = path.read_text(encoding="utf-8")
            for forbidden in ("/" + "Users/", "/" + "Volumes/"):
                self.assertNotIn(forbidden, text, f"{path.name} must not name {forbidden}")


class TestRemoveExactlyWhatWasRegistered(A5Base):
    def _plant_decoys(self):
        files = {
            self.home / "Library" / "LaunchAgents" / "keep-me.plist": b"other agent\n",
            self.home / "Library" / "LaunchAgents" / "notes.txt": b"notes\n",
            self.home / "Documents" / "readme.txt": b"keep\n",
            self.home / ".config" / "systemd" / "user" / "other.service": b"[Service]\nExecStart=/bin/true\n",
        }
        for path, content in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        other_link = self.home / ".config" / "systemd" / "user" / "timers.target.wants" / "other.service"
        other_link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink("../other.service", other_link)

    def test_mac_remove_takes_away_exactly_what_was_registered_under_a_scratch_home(self):
        self._plant_decoys()
        decoys = snapshot(self.home)
        asked, approved, own, reg_a = self.world.register(CLIENT)
        asked_b, approved_b, own_b, reg_b = self.world.register(CLIENT_B)
        plist_a = Path(reg_a["files"][0])
        plist_b = Path(reg_b["files"][0])
        self.assertNotEqual(plist_a, plist_b)
        after_register = snapshot(self.home)
        self.assertEqual(set(after_register) - set(decoys),
                         {str(plist_a.relative_to(self.home)), str(plist_b.relative_to(self.home))})
        for path in decoys:
            self.assertEqual(after_register[path], decoys[path])

        removed_a = core.remove(CLIENT, data_dir=self.data)
        self.assertEqual(removed_a["removed"], [str(plist_a)])
        self.assertFalse(plist_a.exists())
        self.assertTrue(plist_b.is_file())
        state = core.read_state(self.data)
        self.assertEqual(set(state), {CLIENT_B})

        removed_b = core.remove(CLIENT_B, data_dir=self.data)
        self.assertEqual(removed_b["removed"], [str(plist_b)])
        self.assertEqual(snapshot(self.home), decoys)
        self.assertFalse(core.state_path(self.data).exists())
        again = core.remove(CLIENT, data_dir=self.data)
        self.assertEqual(again["removed"], [])
        self.assertEqual(snapshot(self.home), decoys)

    def test_linux_remove_takes_away_exactly_the_three_recorded_paths_under_a_scratch_home(self):
        self._plant_decoys()
        decoys = snapshot(self.home)
        asked, approved, own, reg = self.world.register(platform_name="linux")
        self.assertEqual(reg["scheduler"], "systemd")
        link = self.home / ".config" / "systemd" / "user" / "timers.target.wants" / "ufa-checks-client-a.timer"
        self.assertTrue(link.is_symlink())
        after_register = snapshot(self.home)
        self.assertEqual(set(after_register) - set(decoys), {
            ".config/systemd/user/ufa-checks-client-a.service",
            ".config/systemd/user/ufa-checks-client-a.timer",
            ".config/systemd/user/timers.target.wants/ufa-checks-client-a.timer",
        })
        removed = core.remove(CLIENT, data_dir=self.data)
        self.assertEqual(set(removed["removed"]), set(reg["files"]))
        self.assertFalse(link.is_symlink())
        self.assertEqual(snapshot(self.home), decoys)

    def test_remove_leaves_alone_a_file_whose_content_changed_since_registration(self):
        asked, approved, own, reg = self.world.register()
        plist = Path(reg["files"][0])
        plist.write_text(plist.read_text(encoding="utf-8") + "<!-- changed by someone else -->\n", encoding="utf-8")
        changed = plist.read_bytes()
        removed = core.remove(CLIENT, data_dir=self.data)
        self.assertEqual(removed["removed"], [])
        self.assertEqual(removed["kept"], [str(plist)])
        self.assertTrue(plist.is_file())
        self.assertEqual(plist.read_bytes(), changed)
        self.assertIn("Left alone", removed["line"])
        self.assertFalse(core.state_path(self.data).exists())

    def test_one_client_cannot_see_or_remove_another_clients_job(self):
        asked, approved, own, reg = self.world.register(CLIENT)
        plist = Path(reg["files"][0])
        other_report = core.report(CLIENT_B, data_dir=self.data, platform_name="darwin", now=at(T0))
        self.assertFalse(other_report["registered"])
        self.assertIn("checks run when you ask", other_report["line"])
        other_remove = core.remove(CLIENT_B, data_dir=self.data)
        self.assertEqual(other_remove["removed"], [])
        self.assertTrue(plist.is_file())
        self.assertNotIn(CLIENT_B, core.read_state(self.data))


if __name__ == "__main__":
    unittest.main()
