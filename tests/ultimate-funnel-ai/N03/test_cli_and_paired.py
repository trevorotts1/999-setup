"""N03 command line, paired mode and the edges around them."""
from __future__ import annotations

import json
import os
import plistlib
import re
import shlex
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from n03_support import (
    CLIENT, EXPIRES, LOCATION, OWNER_ID, RUN, T0, FakeTerminal, World, at, files_under,
    parse_ask_output, run_cli, set_tick_exit, snapshot, tick_invocations,
)
from owner import approvals, local, shapes
from schedule import core, jobs, runner


class TestPairedModeStepsAside(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.data = self.tmp / "data"
        self.home.mkdir()
        self.data.mkdir()
        (self.data / "mode.json").write_text(
            json.dumps({"mode": "paired", "command_center_url": "https://cc.example.com"}), encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_with_command_center_present_every_n03_call_steps_aside_and_writes_nothing(self):
        before_home, before_data = snapshot(self.home), snapshot(self.data)
        calls = [
            lambda: core.ask(CLIENT, LOCATION, RUN, expires_at=EXPIRES, data_dir=self.data, now=at(T0)),
            lambda: core.register(CLIENT, "appr-x", home=self.home, data_dir=self.data, platform_name="darwin"),
            lambda: core.report(CLIENT, data_dir=self.data, platform_name="darwin", now=at(T0)),
            lambda: core.remove(CLIENT, data_dir=self.data),
            lambda: core.take_back(CLIENT, "appr-x", data_dir=self.data, now=at(T0)),
            lambda: runner.run_once(CLIENT, data_dir=self.data, platform_name="darwin", now=at(T0)),
        ]
        for call in calls:
            with self.assertRaises(shapes.SteppedAside) as caught:
                call()
            line = caught.exception.line
            self.assertIn("Command Center", line)
            self.assertIn("F52", line)
            self.assertIn("nothing is registered", line)
            self.assertIn("https://cc.example.com", line)
        self.assertEqual(snapshot(self.home), before_home)
        self.assertEqual(snapshot(self.data), before_data)

    def test_cli_in_paired_mode_exits_stepped_aside_for_every_command(self):
        before = snapshot(self.data)
        commands = [
            ["ask", "--client-id", CLIENT, "--location-id", LOCATION, "--run-id", RUN, "--expires-at", EXPIRES],
            ["register", "--client-id", CLIENT, "--approval-id", "appr-x", "--home", str(self.home)],
            ["status", "--client-id", CLIENT],
            ["remove", "--client-id", CLIENT],
            ["take-back", "--client-id", CLIENT, "--approval-id", "appr-x"],
            ["run", "--client-id", CLIENT],
        ]
        for argv in commands:
            with self.subTest(command=argv[0]):
                result = run_cli(*argv, "--data-dir", str(self.data))
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertIn("Command Center", result.stdout)
                self.assertEqual(result.stderr, "")
                self.assertEqual(snapshot(self.data), before)
                self.assertEqual(files_under(self.home), [])

    def test_env_pair_flag_steps_aside_too(self):
        standalone = self.tmp / "standalone"
        with mock.patch.dict(os.environ, {"UFA_PAIRED": "1"}, clear=False):
            with self.assertRaises(shapes.SteppedAside):
                core.report(CLIENT, data_dir=standalone, platform_name="darwin", now=at(T0))
        self.assertFalse(standalone.exists())


class TestCliFlow(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.world = World(self._tmp.name)
        self.tmp = self.world.tmp
        self.home = self.world.home
        self.data = self.world.data
        self.script = self.world.script

    def tearDown(self):
        self._tmp.cleanup()

    def _ask_and_approve(self, *extra):
        result = run_cli("ask", "--client-id", CLIENT, "--location-id", LOCATION, "--run-id", RUN,
                         "--expires-at", EXPIRES, *extra, "--data-dir", str(self.data))
        self.assertEqual(result.returncode, 0, result.stderr)
        approval_id, fingerprint = parse_ask_output(result.stdout)
        own = approvals.OwnerApprovals(self.data, now=at(T0), owner_id=OWNER_ID,
                                       terminal=FakeTerminal("yes\n"))
        own.decide(approval_id, fingerprint)
        return approval_id, result.stdout

    def _age_registration(self, data, client=CLIENT):
        path = Path(data) / "schedule" / "registered.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        past = datetime.now(timezone.utc) - timedelta(hours=1)
        state[client]["registered_at"] = local.time_text(past)
        state[client]["last_window_ts"] = None
        path.write_text(json.dumps(state), encoding="utf-8")

    def test_cli_ask_register_status_run_remove_take_back(self):
        approval_id, ask_output = self._ask_and_approve()
        self.assertIn("separate Terminal window, outside the claude-nine session", ask_output)
        record = json.loads((self.data / "approvals" / f"{approval_id}.json").read_text(encoding="utf-8"))
        self.assertEqual(record["request"]["object"]["id"], "schedule:15m:0700:mon:0900")
        self.assertEqual(record["request"]["kind"], "automation_write")
        self.assertEqual(record["request"]["action"], "schedule.register")
        self.assertIn("every 15 minutes, daily import at 07:00, weekly report on mon at 09:00",
                      record["request"]["plan"])

        registered = run_cli("register", "--client-id", CLIENT, "--approval-id", approval_id,
                             "--home", str(self.home), "--platform", "darwin",
                             "--tick-script", str(self.script), "--python", sys.executable,
                             "--data-dir", str(self.data))
        self.assertEqual(registered.returncode, 0, registered.stderr)
        self.assertIn("Registered one launchd job", registered.stdout)
        plist = self.home / "Library" / "LaunchAgents" / f"{jobs.job_label(CLIENT)}.plist"
        self.assertIn("launchctl bootstrap gui/$(id -u) " + shlex.quote(str(plist)), registered.stdout.splitlines())
        self.assertTrue(plist.is_file())
        self.assertEqual(plistlib.loads(plist.read_bytes())["StartInterval"], 900)

        status = run_cli("status", "--client-id", CLIENT, "--platform", "darwin", "--data-dir", str(self.data))
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn("One launchd job is registered, not started yet", status.stdout)
        self.assertIn("while this machine is on", status.stdout)

        ran = run_cli("run", "--client-id", CLIENT, "--platform", "darwin", "--data-dir", str(self.data))
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertTrue("Not due" in ran.stdout or "Ran the checks" in ran.stdout, ran.stdout)

        removed = run_cli("remove", "--client-id", CLIENT, "--data-dir", str(self.data))
        self.assertEqual(removed.returncode, 0, removed.stderr)
        self.assertIn("Removed the one registered job", removed.stdout)
        self.assertIn("launchctl bootout gui/$(id -u)/" + jobs.job_label(CLIENT), removed.stdout.splitlines())
        self.assertFalse(plist.exists())
        self.assertEqual(files_under(self.home), [])
        gone = run_cli("status", "--client-id", CLIENT, "--platform", "darwin", "--data-dir", str(self.data))
        self.assertEqual(gone.returncode, 0, gone.stderr)
        self.assertIn("checks run when you ask", gone.stdout)

        custom = ("--health-check-minutes", "30", "--import-time", "06:45",
                  "--report-weekday", "fri", "--report-time", "18:30")
        approval2, _ = self._ask_and_approve(*custom)
        record2 = json.loads((self.data / "approvals" / f"{approval2}.json").read_text(encoding="utf-8"))
        self.assertEqual(record2["request"]["object"]["id"], "schedule:30m:0645:fri:1830")
        reg2 = run_cli("register", "--client-id", CLIENT, "--approval-id", approval2,
                       "--home", str(self.home), "--platform", "darwin",
                       "--tick-script", str(self.script), "--python", sys.executable,
                       "--data-dir", str(self.data))
        self.assertEqual(reg2.returncode, 0, reg2.stderr)
        self.assertEqual(plistlib.loads(plist.read_bytes())["StartInterval"], 1800)
        back = run_cli("take-back", "--client-id", CLIENT, "--approval-id", approval2,
                       "--data-dir", str(self.data))
        self.assertEqual(back.returncode, 0, back.stderr)
        self.assertIn("revoked", back.stdout)
        self.assertIn("launchctl bootout gui/$(id -u)/" + jobs.job_label(CLIENT), back.stdout.splitlines())
        self.assertIn("checks run when you ask", back.stdout)
        self.assertFalse(plist.exists())
        self.assertEqual(files_under(self.home), [])

    def test_cli_refusals_exit_four_and_write_nothing(self):
        refused = run_cli("register", "--client-id", CLIENT, "--approval-id", "appr-missing",
                          "--home", str(self.home), "--platform", "darwin", "--data-dir", str(self.data))
        self.assertEqual(refused.returncode, 4)
        self.assertIn("refused:", refused.stderr)
        self.assertEqual(files_under(self.home), [])

        bad_times = run_cli("ask", "--client-id", CLIENT, "--location-id", LOCATION, "--run-id", RUN,
                            "--expires-at", EXPIRES, "--health-check-minutes", "0", "--data-dir", str(self.data))
        self.assertEqual(bad_times.returncode, 4)
        self.assertIn("health_check_minutes", bad_times.stderr)
        self.assertEqual(files_under(self.data / "approvals"), [])

    def test_cli_register_on_an_unsupported_machine_registers_nothing_and_says_checks_run_when_you_ask(self):
        approval_id, _ = self._ask_and_approve()
        result = run_cli("register", "--client-id", CLIENT, "--approval-id", approval_id,
                         "--home", str(self.home), "--platform", "win32",
                         "--tick-script", str(self.script), "--data-dir", str(self.data))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("checks run when you ask", result.stdout)
        self.assertEqual(files_under(self.home), [])
        self.assertFalse(core.state_path(self.data).exists())

    def test_cli_run_exits_one_when_the_tick_fails_or_is_unset(self):
        approval_id, _ = self._ask_and_approve()
        reg = run_cli("register", "--client-id", CLIENT, "--approval-id", approval_id,
                      "--home", str(self.home), "--platform", "darwin",
                      "--tick-script", str(self.script), "--python", sys.executable,
                      "--data-dir", str(self.data))
        self.assertEqual(reg.returncode, 0, reg.stderr)
        self._age_registration(self.data)
        set_tick_exit(self.world.ticks, 1)
        failed = run_cli("run", "--client-id", CLIENT, "--platform", "darwin", "--data-dir", str(self.data))
        self.assertEqual(failed.returncode, 1, failed.stderr)
        self.assertIn("The tick failed", failed.stdout)
        state = core.read_state(self.data)[CLIENT]
        self.assertEqual((state["last_result"], state["last_exit_code"]), ("failed", 1))
        self.assertEqual(tick_invocations(self.world.ticks)[-1]["argv"], ["--client", CLIENT])

        other = World(self.tmp / "notick")
        ask = run_cli("ask", "--client-id", CLIENT, "--location-id", LOCATION, "--run-id", RUN,
                      "--expires-at", EXPIRES, "--data-dir", str(other.data))
        self.assertEqual(ask.returncode, 0, ask.stderr)
        aid, fp = parse_ask_output(ask.stdout)
        approvals.OwnerApprovals(other.data, now=at(T0), owner_id=OWNER_ID,
                                 terminal=FakeTerminal("yes\n")).decide(aid, fp)
        reg2 = run_cli("register", "--client-id", CLIENT, "--approval-id", aid,
                       "--home", str(other.home), "--platform", "darwin",
                       "--python", sys.executable, "--data-dir", str(other.data))
        self.assertEqual(reg2.returncode, 0, reg2.stderr)
        self._age_registration(other.data)
        unset = run_cli("run", "--client-id", CLIENT, "--platform", "darwin", "--data-dir", str(other.data))
        self.assertEqual(unset.returncode, 1, unset.stderr)
        self.assertIn("no tick script is configured", unset.stdout)
        state2 = core.read_state(other.data)[CLIENT]
        self.assertEqual(state2["last_result"], "failed")
        self.assertIsNone(state2["last_exit_code"])


if __name__ == "__main__":
    unittest.main()
