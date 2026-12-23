"""N02 row A6 and the edges around it: paired mode steps aside, no OpenClaw or Command Center folder."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import (
    CLIENT, LOCATION, OWNER_ID, ROOT, RUN, T0, FakeTerminal, at, campaign_record, command,
    files_under, owner, record_opened_paths, request, destination_record, step_event,
)
from owner import approvals, local, shapes, show

CLI = ROOT / ".claude" / "skills" / "ultimate-funnel-ai" / "owner" / "cli.py"
OWNED_FILES = sorted((ROOT / ".claude" / "skills" / "ultimate-funnel-ai" / "owner").glob("*"))
TEST_FILES = sorted((ROOT / "tests" / "ultimate-funnel-ai" / "N02").glob("*.py"))


def cli(*argv, env=None, input_text=None):
    return subprocess.run([sys.executable, str(CLI), *argv], input=input_text, text=True,
                          capture_output=True, timeout=30, env=env)


class TestA6PairedStepsAside(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.data = self.tmp / "data"
        self.data.mkdir(parents=True)
        self.mode = self.data / "mode.json"
        self.mode.write_text(json.dumps({"mode": "paired", "command_center_url": "https://cc.example.com"}),
                             encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_with_command_center_present_asking_steps_aside_and_writes_nothing(self):
        before = files_under(self.data)
        own = owner(self.tmp, data_dir=self.data)
        with self.assertRaises(shapes.SteppedAside) as caught:
            own.ask(CLIENT, LOCATION, RUN, request())
        line = caught.exception.line
        self.assertIn("Command Center", line)
        self.assertIn("approvals inbox", line)
        self.assertIn("Funnel performance view", line)
        self.assertIn("https://cc.example.com", line)
        self.assertIn("nothing is recorded or shown here", line)
        self.assertEqual(files_under(self.data), before)
        self.assertEqual(before, ["mode.json"])

    def test_with_command_center_present_the_yes_take_back_copy_and_show_step_aside(self):
        # Make one pending and one approved record while standalone first.
        own = owner(self.tmp, data_dir=self.data, terminal=FakeTerminal("yes\n"))
        self.mode.unlink()
        asked = own.ask(CLIENT, LOCATION, RUN, request())
        self.mode.write_text(json.dumps({"mode": "paired"}), encoding="utf-8")
        before = files_under(self.data)
        with self.assertRaises(shapes.SteppedAside):
            own.decide(asked["approval_id"], asked["fingerprint"])
        with self.assertRaises(shapes.SteppedAside):
            own.revoke(asked["approval_id"])
        with self.assertRaises(shapes.SteppedAside):
            own.copy_for_publish_gate(CLIENT, RUN, asked["approval_id"], ["page-1"])
        with self.assertRaises(shapes.SteppedAside):
            own.consume(CLIENT, asked["approval_id"])
        with self.assertRaises(shapes.SteppedAside):
            own.check(command(asked["approval_id"]), "publish", {"kind": "page", "id": "run-a:solo:A", "revision": 1})
        with self.assertRaises(shapes.SteppedAside):
            show.show_campaign(show.FileRecords(self.tmp / "records"), CLIENT, RUN, approvals=own,
                               data_dir=self.data, now=at(T0))
        self.assertEqual(files_under(self.data), before)
        self.assertFalse((self.data / "campaign-view-run-a.html").exists())
        # The pending request is still exactly as it was.
        self.mode.unlink()
        self.assertEqual(own.read(CLIENT, asked["approval_id"])["status"], "pending")

    def test_env_pair_flag_steps_aside_too(self):
        standalone = self.tmp / "standalone"
        with mock.patch.dict(os.environ, {"UFA_PAIRED": "1"}, clear=False):
            own = approvals.OwnerApprovals(standalone, now=at(T0))
            with self.assertRaises(shapes.SteppedAside):
                own.ask(CLIENT, LOCATION, RUN, request())
            with self.assertRaises(shapes.SteppedAside):
                show.show_campaign(show.FileRecords(standalone / "stored"), CLIENT, RUN,
                                   approvals=own, data_dir=standalone, now=at(T0))
        self.assertFalse(standalone.exists())

    def test_cli_in_paired_mode_exits_stepped_aside_for_both_commands(self):
        ask = cli("ask", "--client-id", CLIENT, "--location-id", LOCATION, "--run-id", RUN,
                  "--kind", "publish", "--action", "page.publish", "--object-kind", "page",
                  "--object-id", "run-a:solo:A", "--object-revision", "1",
                  "--plan", "Publish the page.", "--audience", "Solo owners",
                  "--expires-at", "2030-01-01T00:00:00Z", "--undo", "Draft again.",
                  "--data-dir", str(self.data))
        self.assertEqual(ask.returncode, 3, ask.stderr)
        self.assertIn("Command Center", ask.stdout)
        self.assertIn("approvals inbox", ask.stdout)
        self.assertEqual(files_under(self.data), ["mode.json"])
        view = cli("show", "--client-id", CLIENT, "--run-id", RUN, "--data-dir", str(self.data),
                   "--records-dir", str(self.tmp / "records"))
        self.assertEqual(view.returncode, 3, view.stderr)
        self.assertIn("Command Center", view.stdout)
        self.assertIn("Funnel performance view", view.stdout)
        self.assertEqual(files_under(self.data), ["mode.json"])


class TestNoOpenClawOrCommandCenterFolder(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.data = self.tmp / "install-data"
        self.decoy_openclaw = self.home / ".openclaw" / "data" / "owner-approvals"
        self.decoy_cc = self.home / "command-center" / "data"
        for folder in (self.decoy_openclaw, self.decoy_cc):
            folder.mkdir(parents=True)
            (folder / "sentinel.json").write_text('{"secret": "DECOY-SENTINEL"}', encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_the_whole_flow_never_opens_an_openclaw_or_command_center_folder(self):
        records = show.FileRecords(self.data / "stored")
        records.put("campaign", campaign_record())
        records.put("destination", destination_record())
        records.emit(step_event("event-1", "offer.confirm", stage="plan", stage_state="done",
                                line="Offer confirmed."))
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}, clear=False):
            with record_opened_paths() as opened:
                own = approvals.OwnerApprovals(self.data, now=at(T0), terminal=FakeTerminal("yes\n"))
                asked = own.ask(CLIENT, LOCATION, RUN, request())
                approved = own.decide(asked["approval_id"], asked["fingerprint"])
                own.copy_for_publish_gate(CLIENT, RUN, approved["approval_id"], ["page-1"])
                result = show.show_campaign(records, CLIENT, RUN, approvals=own, data_dir=self.data, now=at(T0))
                own.revoke(approved["approval_id"])
        self.assertTrue(opened)
        for path in opened:
            lowered = path.lower()
            self.assertNotIn(".openclaw", lowered, path)
            self.assertNotIn("command-center", lowered, path)
            self.assertNotIn("owner-approvals", lowered, path)
        self.assertIn("What is waiting on you", result["text"])
        # The decoy files were never touched: still exactly as planted.
        self.assertEqual((self.decoy_openclaw / "sentinel.json").read_text(encoding="utf-8"),
                         '{"secret": "DECOY-SENTINEL"}')
        self.assertTrue((self.decoy_cc / "sentinel.json").is_file())

    def test_the_data_folder_is_the_installs_own_on_each_platform(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}, clear=True):
            with mock.patch.object(sys, "platform", "darwin"):
                self.assertEqual(local.data_dir(),
                                 self.home / "Library" / "Application Support" / "BlackCEO" / "999" / "ultimate-funnel-ai")
            with mock.patch.object(sys, "platform", "linux"):
                with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.tmp / "xdg")}, clear=False):
                    self.assertEqual(local.data_dir(), self.tmp / "xdg" / "999" / "ultimate-funnel-ai")
                self.assertEqual(local.data_dir(), self.home / ".local" / "share" / "999" / "ultimate-funnel-ai")
            with mock.patch.object(sys, "platform", "win32"):
                with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp / "localappdata")}, clear=False):
                    self.assertEqual(local.data_dir(),
                                     self.tmp / "localappdata" / "BlackCEO" / "999" / "ultimate-funnel-ai")
            with mock.patch.dict(os.environ, {"UFA_OWNER_DATA_DIR": str(self.tmp / "custom")}, clear=False):
                self.assertEqual(local.data_dir(), self.tmp / "custom")
                self.assertEqual(local.data_dir(self.tmp / "explicit"), self.tmp / "explicit")
        for platform in ("darwin", "linux", "win32"):
            with mock.patch.object(sys, "platform", platform):
                folder = str(local.data_dir(self.tmp / "explicit"))
                self.assertNotIn(".openclaw", folder)
                self.assertNotIn("command-center", folder)

    def test_no_owned_file_names_an_openclaw_folder_an_absolute_machine_path_or_a_secret_lookup(self):
        for path in OWNED_FILES:
            if path.is_dir() or path.suffix not in (".py", ".md"):
                continue
            text = path.read_text(encoding="utf-8")
            for forbidden in (".openclaw", "MISSION_CONTROL_URL", "MC_API_TOKEN", "command-center",
                              "/" + "Users/", "/" + "Volumes/", "OWNER_APPROVAL_STATE_DIR"):
                self.assertNotIn(forbidden, text, f"{path.name} must not name {forbidden}")
        for path in TEST_FILES:
            text = path.read_text(encoding="utf-8")
            for forbidden in ("/" + "Users/", "/" + "Volumes/"):
                self.assertNotIn(forbidden, text, f"{path.name} must not name {forbidden}")


class TestCliFlows(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.data = self.tmp / "data"

    def tearDown(self):
        self._tmp.cleanup()

    def test_cli_ask_then_copy_publish_gate_then_take_back(self):
        asked = cli("ask", "--client-id", CLIENT, "--location-id", LOCATION, "--run-id", RUN,
                    "--kind", "publish", "--action", "page.publish", "--object-kind", "page",
                    "--object-id", "run-a:solo:A", "--object-revision", "1",
                    "--plan", "Publish the page for solo owners.", "--audience", "Solo owners who clicked the ad",
                    "--expires-at", "2030-01-01T00:00:00Z", "--undo", "The page goes back to a draft.",
                    "--data-dir", str(self.data))
        self.assertEqual(asked.returncode, 0, asked.stderr)
        self.assertIn("separate Terminal window, outside the claude-nine session", asked.stdout)
        match = re.search(r"yes --approval-id (\S+) --expect ([0-9a-f]{64})", asked.stdout)
        self.assertIsNotNone(match, asked.stdout)
        approval_id, fingerprint = match.group(1), match.group(2)
        own = owner(self.tmp, data_dir=self.data, terminal=FakeTerminal("yes\n"))
        own.decide(approval_id, fingerprint)
        copy = cli("copy-publish-gate", "--client-id", CLIENT, "--run-id", RUN,
                   "--approval-id", approval_id, "--page-id", "page-1", "--data-dir", str(self.data))
        self.assertEqual(copy.returncode, 0, copy.stderr)
        gate = json.loads(copy.stdout)
        self.assertEqual(set(gate), {"approval_ref", "store_folder"})
        self.assertEqual(gate["approval_ref"], approval_id)
        self.assertTrue((Path(gate["store_folder"]) / f"{approval_id}.json").is_file())
        back = cli("take-back", "--approval-id", approval_id, "--data-dir", str(self.data))
        self.assertEqual(back.returncode, 0, back.stderr)
        self.assertEqual(own.read(CLIENT, approval_id)["status"], "revoked")
        again = cli("copy-publish-gate", "--client-id", CLIENT, "--run-id", RUN,
                    "--approval-id", approval_id, "--page-id", "page-1", "--data-dir", str(self.data))
        self.assertEqual(again.returncode, 4)
        self.assertIn("refused", again.stderr.lower())


if __name__ == "__main__":
    unittest.main()
