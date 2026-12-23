"""N03-A4: with no schedule or no supported scheduler reports say "checks run when you ask", never a promised time."""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
from datetime import timedelta

from n03_support import (
    CLIENT, OWNER_ID, SKILL_DIR, T0, World, approve, at, files_under, tick_invocations,
)
from schedule import core, jobs, runner

CLOCK_IN_LINE = re.compile(r"\b[0-2]?[0-9]:[0-5][0-9]\b")


class TestHonestReports(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.world = World(self._tmp.name)
        self.home = self.world.home
        self.data = self.world.data
        self.ticks = self.world.ticks

    def tearDown(self):
        self._tmp.cleanup()

    def test_with_no_schedule_reports_say_checks_run_when_you_ask(self):
        report = core.report(CLIENT, data_dir=self.data, platform_name="darwin", now=at(T0))
        self.assertFalse(report["registered"])
        self.assertIn("checks run when you ask", report["line"])
        self.assertNotRegex(report["line"], CLOCK_IN_LINE)

        attempt = runner.run_once(CLIENT, data_dir=self.data, platform_name="darwin", now=at(T0))
        self.assertFalse(attempt["ran"])
        self.assertEqual(attempt["reason"], "no_schedule")
        self.assertIn("checks run when you ask", attempt["line"])
        self.assertEqual(tick_invocations(self.ticks), [])

        asked, approved, own, reg = self.world.register()
        removed = core.remove(CLIENT, data_dir=self.data)
        self.assertTrue(removed["removed"])
        after = core.report(CLIENT, data_dir=self.data, platform_name="darwin", now=at(T0))
        self.assertFalse(after["registered"])
        self.assertIn("checks run when you ask", after["line"])
        self.assertNotRegex(after["line"], CLOCK_IN_LINE)

    def test_no_supported_scheduler_registers_nothing_and_says_checks_run_when_you_ask(self):
        asked, approved, own = self.world.approve()
        for platform_name in ("win32", "freebsd"):
            with self.subTest(platform=platform_name):
                result = core.register(CLIENT, approved["approval_id"], home=self.home, data_dir=self.data,
                                       platform_name=platform_name, tick_script=self.world.script,
                                       python=sys.executable, now=at(T0), owner_id=OWNER_ID)
                self.assertFalse(result["registered"])
                self.assertIsNone(result["scheduler"])
                self.assertEqual(result["platform"], platform_name)
                self.assertIn("checks run when you ask", result["line"])
                self.assertNotRegex(result["line"], CLOCK_IN_LINE)
                self.assertNotIn("every", result["line"].lower())
                self.assertEqual(files_under(self.home), [])
                self.assertEqual(core.read_state(self.data), {})

                report = core.report(CLIENT, data_dir=self.data, platform_name=platform_name, now=at(T0))
                self.assertFalse(report["registered"])
                self.assertIn("checks run when you ask", report["line"])
                self.assertNotRegex(report["line"], CLOCK_IN_LINE)

                attempt = runner.run_once(CLIENT, data_dir=self.data, platform_name=platform_name,
                                          now=at(T0 + timedelta(minutes=15)))
                self.assertFalse(attempt["ran"])
                self.assertEqual(attempt["reason"], "no_supported_scheduler")
                self.assertIn("checks run when you ask", attempt["line"])
                self.assertEqual(tick_invocations(self.ticks), [])

    def test_a_registered_report_never_promises_a_time_from_a_machine_that_may_be_off(self):
        asked, approved, own, reg = self.world.register()
        report = core.report(CLIENT, data_dir=self.data, platform_name="darwin", now=at(T0))
        self.assertTrue(report["registered"])
        self.assertIn("runs only while this machine is on", report["line"])
        self.assertIn("times the person approved", report["line"])
        self.assertIn("Last run: has not run yet", report["line"])
        for promise in ("will be sent", "will run at", "Monday at", "every Monday"):
            self.assertNotIn(promise, report["line"])

        ran = self.world.run_once(T0 + timedelta(minutes=15))
        self.assertTrue(ran["ran"])
        after = core.report(CLIENT, data_dir=self.data, platform_name="darwin",
                            now=at(T0 + timedelta(minutes=16)))
        self.assertIn("Last run: 2026-12-23T12:15:00Z", after["line"])
        self.assertIn("runs only while this machine is on", after["line"])

    def test_a_registered_report_says_not_started_yet_until_the_first_run(self):
        for platform_name in ("darwin", "linux"):
            with self.subTest(platform=platform_name):
                self.world.register(platform_name=platform_name)
                before = core.report(CLIENT, data_dir=self.data, platform_name=platform_name, now=at(T0))
                self.assertTrue(before["registered"])
                self.assertIsNone(before["last_run_at"])
                self.assertIn("registered, not started yet", before["line"])

                self.assertTrue(self.world.run_once(T0 + timedelta(minutes=15), platform_name=platform_name)["ran"])
                after = core.report(CLIENT, data_dir=self.data, platform_name=platform_name,
                                    now=at(T0 + timedelta(minutes=16)))
                self.assertNotIn("not started yet", after["line"])

    def test_the_skill_text_never_promises_a_time(self):
        text = (SKILL_DIR / "README.md").read_text(encoding="utf-8")
        self.assertIn("checks run when you ask", text)
        self.assertIn("Never promise a time from a machine that may be switched off", text)
        self.assertIn("only while the machine is on", text)
        for promise in ("will be sent", "Monday at 9", "every Monday"):
            self.assertNotIn(promise, text)

    def test_unsupported_line_names_no_scheduler(self):
        line = jobs.unsupported_line("win32")
        self.assertIn("checks run when you ask", line)
        self.assertIn("no supported scheduler", line)
        self.assertIsNone(jobs.scheduler_for("win32"))
        self.assertIsNone(jobs.scheduler_for("plan9"))
        self.assertEqual(jobs.scheduler_for("darwin"), "launchd")
        self.assertEqual(jobs.scheduler_for("linux"), "systemd")


if __name__ == "__main__":
    unittest.main()
