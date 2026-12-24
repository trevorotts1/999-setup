"""N03-A1: no job is registered without a current yes that names the times, and taking the yes back removes it."""
from __future__ import annotations

import json
import plistlib
import sys
import tempfile
import unittest
from datetime import timedelta

from n03_support import (
    CLIENT, EXPIRES, LOCATION, OWNER_ID, RUN, T0, FakeTerminal, World, approve, at,
    files_under, tick_invocations,
)
from owner import approvals, local, shapes
from schedule import core, jobs


class A1Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.world = World(self._tmp.name)
        self.tmp = self.world.tmp
        self.home = self.world.home
        self.data = self.world.data

    def tearDown(self):
        self._tmp.cleanup()

    def register(self, approval_id, **over):
        kwargs = dict(home=self.home, data_dir=self.data, platform_name="darwin",
                      tick_script=self.world.script, python=sys.executable,
                      now=at(T0), owner_id=OWNER_ID)
        kwargs.update(over)
        return core.register(CLIENT, approval_id, **kwargs)


class TestNoJobWithoutCurrentYes(A1Base):
    def test_register_refuses_without_an_approval_and_writes_nothing(self):
        with self.assertRaises(shapes.Refusal) as caught:
            self.register("appr-does-not-exist")
        self.assertIn("no such approval", str(caught.exception))
        self.assertEqual(files_under(self.home), [])
        self.assertFalse(core.state_path(self.data).exists())
        with self.assertRaises(shapes.NoClient):
            core.register("", "appr-x", home=self.home, data_dir=self.data, platform_name="darwin",
                          tick_script=self.world.script, now=at(T0))
        self.assertEqual(files_under(self.home), [])

    def test_a_pending_request_is_not_a_yes_and_registers_nothing(self):
        asked = core.ask(CLIENT, LOCATION, RUN, expires_at=EXPIRES, data_dir=self.data,
                         now=at(T0), owner_id=OWNER_ID)
        with self.assertRaises(shapes.Refusal) as caught:
            self.register(asked["approval_id"])
        self.assertIn("pending", str(caught.exception))
        self.assertEqual(files_under(self.home), [])
        self.assertFalse(core.state_path(self.data).exists())

    def test_a_yes_that_does_not_name_the_times_or_the_right_action_is_refused(self):
        own = approvals.OwnerApprovals(self.data, now=at(T0), owner_id=OWNER_ID,
                                       terminal=FakeTerminal("yes\n"))
        bad_requests = [
            # The right question, but the object id names no schedule times.
            {"kind": "automation_write", "action": "schedule.register",
             "object": {"kind": "job", "id": "job-1"}, "plan": "Run checks.",
             "audience": "Owner", "amount": None, "expires_at": EXPIRES, "undo": "Take it back."},
            {"kind": "automation_write", "action": "schedule.register",
             "object": {"kind": "job", "id": "schedule:0m:0700:mon:0900"}, "plan": "Run checks.",
             "audience": "Owner", "amount": None, "expires_at": EXPIRES, "undo": "Take it back."},
            # Times it names, but not a yes for registering scheduled checks.
            {"kind": "publish", "action": "page.publish",
             "object": {"kind": "job", "id": "schedule:15m:0700:mon:0900"},
             "plan": "Publish a page.", "audience": "Owner", "amount": None,
             "expires_at": EXPIRES, "undo": "Put it back."},
            # Wrong object kind, even with a schedule id.
            {"kind": "automation_write", "action": "schedule.register",
             "object": {"kind": "page", "id": "schedule:15m:0700:mon:0900"},
             "plan": "Run checks.", "audience": "Owner", "amount": None,
             "expires_at": EXPIRES, "undo": "Take it back."},
        ]
        for request in bad_requests:
            with self.subTest(request=request["object"]):
                asked = own.ask(CLIENT, LOCATION, RUN, request)
                own.decide(asked["approval_id"], asked["fingerprint"])
                with self.assertRaises(shapes.Refusal):
                    self.register(asked["approval_id"])
        self.assertEqual(files_under(self.home), [])
        self.assertFalse(core.state_path(self.data).exists())

    def test_an_expired_or_used_yes_registers_nothing(self):
        asked, approved, _ = approve(data_dir=self.data, expires_at=local.time_text(T0 + timedelta(minutes=20)))
        with self.assertRaises(shapes.Refusal) as expired:
            self.register(approved["approval_id"], now=at(T0 + timedelta(hours=1)))
        self.assertIn("expired", str(expired.exception))
        self.assertEqual(files_under(self.home), [])

        asked2, approved2, own2 = approve(data_dir=self.data)
        own2.consume(CLIENT, approved2["approval_id"])
        with self.assertRaises(shapes.Refusal) as used:
            self.register(approved2["approval_id"])
        self.assertIn("superseded", str(used.exception))
        self.assertEqual(files_under(self.home), [])


class TestCurrentYesRegistersOneJob(A1Base):
    def test_a_current_yes_naming_the_times_registers_one_job_and_only_those_times(self):
        custom = {"health_check_minutes": 20, "import_time": "06:30",
                  "report_weekday": "tue", "report_time": "10:15"}
        asked, approved, own = approve(data_dir=self.data, times=custom)
        self.assertEqual(asked["object_id"], "schedule:20m:0630:tue:1015")
        self.assertIn("every 20 minutes", asked["message"])
        self.assertIn("06:30", asked["message"])
        self.assertIn("tue at 10:15", asked["message"])
        record = json.loads((self.data / "approvals" / f"{approved['approval_id']}.json").read_text())
        self.assertEqual(record["request"]["object"], {"kind": "job", "id": "schedule:20m:0630:tue:1015"})
        self.assertEqual(record["request"]["kind"], "automation_write")
        self.assertEqual(record["request"]["action"], "schedule.register")

        result = self.register(approved["approval_id"])
        self.assertTrue(result["registered"])
        self.assertFalse(result["reused"])
        self.assertEqual(result["scheduler"], "launchd")
        self.assertEqual(result["times"], custom)
        plist = self.home / "Library" / "LaunchAgents" / f"{jobs.job_label(CLIENT)}.plist"
        self.assertEqual(result["files"], [str(plist)])
        self.assertEqual(files_under(self.home), [str(plist.relative_to(self.home))])
        payload = plistlib.loads(plist.read_bytes())
        self.assertEqual(payload["Label"], jobs.job_label(CLIENT))
        self.assertEqual(payload["StartInterval"], 20 * 60)
        state = core.read_state(self.data)[CLIENT]
        self.assertEqual(state["approval_id"], approved["approval_id"])
        self.assertEqual(state["times"], custom)
        self.assertEqual(state["registered_at"], local.time_text(T0))
        self.assertEqual(state["platform"], "darwin")

        again = self.register(approved["approval_id"])
        self.assertTrue(again["registered"])
        self.assertTrue(again["reused"])
        self.assertEqual(files_under(self.home), [str(plist.relative_to(self.home))])


class TestTakingTheYesBack(A1Base):
    def test_take_back_through_n03_removes_the_job(self):
        asked, approved, own = approve(data_dir=self.data)
        self.register(approved["approval_id"])
        plist = self.home / "Library" / "LaunchAgents" / f"{jobs.job_label(CLIENT)}.plist"
        self.assertTrue(plist.is_file())
        result = core.take_back(CLIENT, approved["approval_id"], data_dir=self.data, now=at(T0),
                                owner_id=OWNER_ID, reason="not now")
        self.assertEqual(result["revoked"]["status"], "revoked")
        self.assertIn(str(plist), result["removed"])
        self.assertFalse(plist.exists())
        self.assertIn("checks run when you ask", result["line"])
        self.assertEqual(own.read(CLIENT, approved["approval_id"])["status"], "revoked")
        self.assertFalse(core.state_path(self.data).exists())
        reported = core.report(CLIENT, data_dir=self.data, platform_name="darwin", now=at(T0))
        self.assertFalse(reported["registered"])
        self.assertIn("checks run when you ask", reported["line"])

    def test_taking_the_yes_back_through_n02_removes_the_job_at_the_next_report_or_run(self):
        asked, approved, own = approve(data_dir=self.data)
        self.register(approved["approval_id"])
        plist = self.home / "Library" / "LaunchAgents" / f"{jobs.job_label(CLIENT)}.plist"
        self.assertTrue(plist.is_file())
        own.revoke(approved["approval_id"], client_id=CLIENT, reason="changed my mind")
        self.assertTrue(plist.is_file())  # N02 does not know about the scheduler job
        reported = core.report(CLIENT, data_dir=self.data, platform_name="darwin", now=at(T0))
        self.assertFalse(reported["registered"])
        self.assertIn(str(plist), reported["removed"])
        self.assertFalse(plist.exists())
        self.assertIn("checks run when you ask", reported["line"])
        self.assertFalse(core.state_path(self.data).exists())

    def test_a_taken_back_yes_with_no_job_removes_nothing(self):
        asked, approved, own = approve(data_dir=self.data)
        result = core.take_back(CLIENT, approved["approval_id"], data_dir=self.data, now=at(T0),
                                owner_id=OWNER_ID)
        self.assertEqual(result["removed"], [])
        self.assertEqual(files_under(self.home), [])

    def test_an_expired_yes_removes_the_job_at_the_next_run(self):
        asked, approved, own = approve(data_dir=self.data,
                                       expires_at=local.time_text(T0 + timedelta(minutes=20)))
        self.register(approved["approval_id"], now=at(T0))
        plist = self.home / "Library" / "LaunchAgents" / f"{jobs.job_label(CLIENT)}.plist"
        self.assertTrue(plist.is_file())
        result = self.world.run_once(T0 + timedelta(hours=1))
        self.assertFalse(result["ran"])
        self.assertEqual(result["reason"], "yes_gone")
        self.assertIn(str(plist), result["removed"])
        self.assertFalse(plist.exists())
        self.assertEqual(tick_invocations(self.world.ticks), [])
        self.assertIn("checks run when you ask", result["line"])


if __name__ == "__main__":
    unittest.main()
