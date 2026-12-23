"""N03-A2: the Mac launch agent and the Linux user timer are built as text, proven by parsing, nothing started."""
from __future__ import annotations

import ast
import configparser
import os
import plistlib
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from n03_support import (
    CLIENT, CLIENT_B, OWNER_ID, SKILL_DIR, T0, World, approve, at, files_under,
)
from owner import local, shapes
from schedule import core, jobs


class A2Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.world = World(self._tmp.name)
        self.tmp = self.world.tmp
        self.home = self.world.home
        self.data = self.world.data
        self.script = self.world.script

    def tearDown(self):
        self._tmp.cleanup()


class TestJobTexts(A2Base):
    def test_mac_job_is_a_launch_agent_plist_built_as_text_and_parses(self):
        files = jobs.job_files("darwin", home=self.home, data_dir=self.data, client_id=CLIENT,
                               python="/usr/bin/python3", cli_path="/opt/ufa/schedule/cli.py",
                               tick_script="/opt/ufa/scheduler/tick.py", health_check_minutes=15)
        self.assertEqual(files["scheduler"], "launchd")
        self.assertEqual(files["label"], "com.blackceo.ultimate-funnel-ai.checks.client-a")
        expected_path = self.home / "Library" / "LaunchAgents" / f"{files['label']}.plist"
        self.assertEqual(files["paths"], [str(expected_path)])
        self.assertEqual(len(files["files"]), 1)
        entry = files["files"][0]
        self.assertEqual(entry["kind"], "file")
        self.assertEqual(Path(entry["path"]), expected_path)
        payload = plistlib.loads(entry["text"].encode("utf-8"))
        self.assertEqual(payload["Label"], files["label"])
        self.assertEqual(payload["ProgramArguments"], [
            "/usr/bin/python3", "/opt/ufa/schedule/cli.py", "run",
            "--client-id", CLIENT, "--data-dir", str(self.data),
            "--tick-script", "/opt/ufa/scheduler/tick.py",
        ])
        self.assertEqual(payload["StartInterval"], 900)
        self.assertIs(payload["RunAtLoad"], False)
        self.assertEqual(payload["ProcessType"], "Background")

        other = jobs.job_files("darwin", home=self.home, data_dir=self.data, client_id=CLIENT,
                               python="/usr/bin/python3", cli_path="/opt/ufa/schedule/cli.py",
                               tick_script=None, health_check_minutes=20)
        payload2 = plistlib.loads(other["files"][0]["text"].encode("utf-8"))
        self.assertEqual(payload2["StartInterval"], 1200)
        self.assertNotIn("--tick-script", payload2["ProgramArguments"])

    def test_linux_job_is_a_user_timer_and_service_built_as_text_and_parses(self):
        files = jobs.job_files("linux", home=self.home, data_dir=self.data, client_id=CLIENT,
                               python="/usr/bin/python3", cli_path="/opt/ufa/schedule/cli.py",
                               tick_script="/opt/ufa/scheduler/tick.py", health_check_minutes=15)
        self.assertEqual(files["scheduler"], "systemd")
        unit_dir = self.home / ".config" / "systemd" / "user"
        service_path = unit_dir / "ufa-checks-client-a.service"
        timer_path = unit_dir / "ufa-checks-client-a.timer"
        link_path = unit_dir / "timers.target.wants" / "ufa-checks-client-a.timer"
        self.assertEqual(files["paths"], [str(service_path), str(timer_path), str(link_path)])
        by_path = {Path(entry["path"]): entry for entry in files["files"]}
        self.assertEqual(by_path[service_path]["kind"], "file")
        self.assertEqual(by_path[timer_path]["kind"], "file")
        self.assertEqual(by_path[link_path]["kind"], "symlink")
        self.assertEqual(by_path[link_path]["target"], "../ufa-checks-client-a.timer")

        timer = configparser.ConfigParser(interpolation=None)
        timer.read_string(by_path[timer_path]["text"])
        self.assertEqual(timer["Timer"]["OnCalendar"], "*-*-* *:0/15")
        self.assertEqual(timer["Timer"]["Persistent"], "true")
        self.assertEqual(timer["Timer"]["Unit"], "ufa-checks-client-a.service")
        self.assertEqual(timer["Install"]["WantedBy"], "timers.target")

        service = configparser.ConfigParser(interpolation=None)
        service.read_string(by_path[service_path]["text"])
        self.assertEqual(service["Service"]["Type"], "oneshot")
        exec_start = service["Service"]["ExecStart"]
        for piece in ('"/usr/bin/python3"', '"/opt/ufa/schedule/cli.py"', '"run"',
                      '"--client-id" "' + CLIENT + '"', '"--data-dir" "' + str(self.data) + '"',
                      '"--tick-script" "/opt/ufa/scheduler/tick.py"'):
            self.assertIn(piece, exec_start)

        every_twenty = jobs.job_files("linux", home=self.home, data_dir=self.data, client_id=CLIENT,
                                      python="/usr/bin/python3", cli_path="/opt/ufa/schedule/cli.py",
                                      tick_script=None, health_check_minutes=20)
        timer2 = configparser.ConfigParser(interpolation=None)
        timer2.read_string(every_twenty["files"][1]["text"])
        self.assertEqual(timer2["Timer"]["OnCalendar"], "*-*-* *:0/20")

    def test_register_writes_the_text_under_a_scratch_home_and_starts_nothing(self):
        asked, approved, own = approve(data_dir=self.data)
        def no_process(*args, **kwargs):
            raise AssertionError("register must never load, enable or start anything")
        with mock.patch.object(subprocess, "run", side_effect=no_process), \
                mock.patch.object(subprocess, "Popen", side_effect=no_process), \
                mock.patch.object(os, "system", side_effect=no_process):
            mac = core.register(CLIENT, approved["approval_id"], home=self.home, data_dir=self.data,
                                platform_name="darwin", tick_script=self.script, python="/usr/bin/python3",
                                now=at(T0), owner_id=OWNER_ID)
            self.assertTrue(mac["registered"])
            mac_plist = self.home / "Library" / "LaunchAgents" / f"{jobs.job_label(CLIENT)}.plist"
            payload = plistlib.loads(mac_plist.read_bytes())
            self.assertEqual(payload["Label"], jobs.job_label(CLIENT))
            self.assertEqual(payload["StartInterval"], 900)
            self.assertEqual(mac["files"], [str(mac_plist)])
            self.assertEqual(files_under(self.home), [str(mac_plist.relative_to(self.home))])

            linux = core.register(CLIENT, approved["approval_id"], home=self.home, data_dir=self.data,
                                  platform_name="linux", tick_script=self.script, python="/usr/bin/python3",
                                  now=at(T0), owner_id=OWNER_ID)
            self.assertTrue(linux["registered"])
            self.assertEqual(linux["scheduler"], "systemd")
            link = self.home / ".config" / "systemd" / "user" / "timers.target.wants" / "ufa-checks-client-a.timer"
            self.assertTrue(link.is_symlink())
            self.assertEqual(os.readlink(link), "../ufa-checks-client-a.timer")
            timer = configparser.ConfigParser(interpolation=None)
            timer.read_string((self.home / ".config" / "systemd" / "user" / "ufa-checks-client-a.timer").read_text())
            self.assertEqual(timer["Timer"]["Persistent"], "true")
            self.assertFalse(mac_plist.exists())  # the Mac job was replaced by this client's one Linux job

    def test_no_home_argument_uses_the_scratch_home_even_when_it_is_empty(self):
        asked, approved, own = approve(data_dir=self.data)
        env = {"HOME": str(self.home), "UFA_OWNER_DATA_DIR": str(self.data)}
        with mock.patch.dict(os.environ, env, clear=False):
            result = core.register(CLIENT, approved["approval_id"], home=None, data_dir=None,
                                   platform_name="darwin", tick_script=self.script, python="/usr/bin/python3",
                                   now=at(T0), owner_id=OWNER_ID)
        expected = self.home / "Library" / "LaunchAgents" / f"{jobs.job_label(CLIENT)}.plist"
        self.assertEqual(result["files"], [str(expected)])
        self.assertTrue(expected.is_file())
        self.assertTrue((self.data / "schedule" / "registered.json").is_file())
        removed = core.remove(CLIENT, data_dir=self.data)
        self.assertEqual(removed["removed"], [str(expected)])
        self.assertFalse(expected.exists())

    def test_register_returns_the_one_line_that_starts_the_job_now(self):
        for folder in ("home", "a home with spaces"):
            home = self.tmp / "start" / folder
            with self.subTest(folder=folder):
                _, _, _, mac = self.world.register(CLIENT, home=home)
                plist = home / "Library" / "LaunchAgents" / f"{jobs.job_label(CLIENT)}.plist"
                self.assertTrue(plist.is_file())
                self.assertEqual(mac["start_line"], "launchctl bootstrap gui/$(id -u) " + shlex.quote(str(plist)))
                self.assertEqual(shlex.split(mac["start_line"])[-1], str(plist))  # one word when pasted

                _, _, _, linux = self.world.register(CLIENT_B, home=home, platform_name="linux")
                timer = home / ".config" / "systemd" / "user" / "ufa-checks-client-b.timer"
                self.assertTrue(timer.is_file())
                self.assertEqual(linux["start_line"], "systemctl --user daemon-reload && "
                                                      "systemctl --user enable --now " + timer.name)

                for result in (mac, linux):
                    self.assertIn(result["start_line"], result["line"].splitlines())  # alone on its line
                    self.assertIn("To start it now", result["line"])
                    self.assertIn("Otherwise it starts at the next login.", result["line"])

    def test_remove_and_take_back_return_the_line_that_stops_a_job_the_person_started(self):
        expected = {"darwin": "launchctl bootout gui/$(id -u)/" + jobs.job_label(CLIENT),
                    "linux": "systemctl --user disable --now ufa-checks-client-a.timer"}

        def no_process(*args, **kwargs):
            raise AssertionError("the stop line is for the person; the code never runs it")
        for platform_name, stop_line in expected.items():
            for way in ("remove", "take_back"):
                with self.subTest(platform=platform_name, way=way), \
                        mock.patch.object(subprocess, "run", side_effect=no_process), \
                        mock.patch.object(subprocess, "Popen", side_effect=no_process), \
                        mock.patch.object(os, "system", side_effect=no_process):
                    _, approved, _, reg = self.world.register(platform_name=platform_name)
                    if way == "remove":
                        result = core.remove(CLIENT, data_dir=self.data)
                    else:
                        result = core.take_back(CLIENT, approved["approval_id"], data_dir=self.data,
                                                now=at(T0), owner_id=OWNER_ID)
                    self.assertEqual(set(result["removed"]), set(reg["files"]))
                    self.assertEqual(result["stop_line"], stop_line)
                    self.assertIn(stop_line, result["line"].splitlines())
        # With no job there is nothing to stop, and no line pretends there is.
        self.assertIsNone(core.remove(CLIENT, data_dir=self.data)["stop_line"])
        _, approved, _ = self.world.approve()
        self.assertIsNone(core.take_back(CLIENT, approved["approval_id"], data_dir=self.data,
                                         now=at(T0), owner_id=OWNER_ID)["stop_line"])

    def test_nothing_in_the_schedule_code_loads_enables_or_starts_a_scheduler(self):
        for name in ("core.py", "times.py", "__init__.py", "cli.py"):
            source = (SKILL_DIR / name).read_text(encoding="utf-8")
            for forbidden in ("launchctl", "systemctl", "crontab", "os.system", "subprocess"):
                self.assertNotIn(forbidden, source, f"{name} must not use {forbidden}")
        # jobs.py may name the scheduler's own command in the two texts the person pastes, nowhere else,
        # and it can reach nothing that starts a process.
        jobs_source = (SKILL_DIR / "jobs.py").read_text(encoding="utf-8")
        for forbidden in ("crontab", "os.system", "subprocess", "import os", "__import__", "importlib"):
            self.assertNotIn(forbidden, jobs_source)
        rest = jobs_source
        for node in ast.parse(jobs_source).body:
            if isinstance(node, ast.FunctionDef) and node.name in ("start_line", "stop_line"):
                rest = rest.replace(ast.get_source_segment(jobs_source, node), "")
        for forbidden in ("launchctl", "systemctl"):
            self.assertNotIn(forbidden, rest)
        runner_source = (SKILL_DIR / "runner.py").read_text(encoding="utf-8")
        for forbidden in ("launchctl", "systemctl", "crontab", "os.system"):
            self.assertNotIn(forbidden, runner_source)
        # The only process the runner starts is the tick script, with the client and nothing else.
        from schedule import runner
        self.assertEqual(runner._tick_argv("/usr/bin/python3", "/opt/ufa/tick.py", CLIENT),
                         ["/usr/bin/python3", "/opt/ufa/tick.py", "--client", CLIENT])


if __name__ == "__main__":
    unittest.main()
