"""N03-A3: each run calls the tick with no model under the one-writer lease, records its time, catches up once."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from n03_support import (
    CLIENT, OWNER_ID, SKILL_DIR, T0, World, at, set_tick_exit, tick_invocations,
)
from owner import local, shapes
from schedule import core, runner


def minutes_after(base, **delta):
    return base + timedelta(**delta)


class A3Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.world = World(self._tmp.name)
        self.tmp = self.world.tmp
        self.home = self.world.home
        self.data = self.world.data
        self.ticks = self.world.ticks
        self.script = self.world.script

    def tearDown(self):
        self._tmp.cleanup()

    def lease_path(self):
        return self.data / "schedule" / "leases" / "client-a.ufa-schedule-runner.json"


class TestRunUnderLease(A3Base):
    def test_each_run_calls_the_tick_with_no_model_under_the_lease_and_records_its_time(self):
        asked, approved, own, reg = self.world.register()
        self.assertTrue(reg["registered"])
        result = self.world.run_once(T0 + timedelta(minutes=15))
        self.assertTrue(result["ran"])
        self.assertEqual(result["result"], "ok")
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["ran_at"], "2026-12-23T12:15:00Z")
        self.assertEqual(result["window_at"], "2026-12-23T12:15:00Z")
        self.assertEqual(result["missed_windows"], 0)
        self.assertFalse(result["caught_up_once"])
        self.assertIn("Ran the checks at 2026-12-23T12:15:00Z (tick exited 0).", result["line"])

        invocations = tick_invocations(self.ticks)
        self.assertEqual(len(invocations), 1)
        self.assertEqual(invocations[0]["argv"], ["--client", CLIENT])
        self.assertNotIn("model", " ".join(invocations[0]["argv"]).lower())

        state = core.read_state(self.data)[CLIENT]
        self.assertEqual(state["approval_id"], approved["approval_id"])
        self.assertEqual(state["last_run_at"], "2026-12-23T12:15:00Z")
        self.assertEqual(state["last_result"], "ok")
        self.assertEqual(state["last_exit_code"], 0)
        self.assertEqual(state["run_count"], 1)
        self.assertEqual(state["runs"], [{
            "ran_at": "2026-12-23T12:15:00Z", "window_at": "2026-12-23T12:15:00Z",
            "missed_windows": 0, "result": "ok", "exit_code": 0}])

        lease = json.loads(self.lease_path().read_text(encoding="utf-8"))
        runner.check_lease(lease)
        self.assertEqual(lease["client_id"], CLIENT)
        self.assertEqual(lease["name"], "ufa-schedule-runner")
        self.assertTrue(lease["holder"].startswith("run-"))
        self.assertEqual(lease["epoch"], 1)
        self.assertEqual(lease["until"], "2026-12-23T12:15:00Z")  # given back: expired at once

        again_same_window = self.world.run_once(T0 + timedelta(minutes=15, seconds=30))
        self.assertFalse(again_same_window["ran"])
        self.assertEqual(again_same_window["reason"], "not_due")
        self.assertEqual(len(tick_invocations(self.ticks)), 1)
        self.assertEqual(core.read_state(self.data)[CLIENT]["run_count"], 1)

        next_window = self.world.run_once(T0 + timedelta(minutes=30))
        self.assertTrue(next_window["ran"])
        self.assertEqual(next_window["ran_at"], "2026-12-23T12:30:00Z")
        self.assertEqual(len(tick_invocations(self.ticks)), 2)
        state = core.read_state(self.data)[CLIENT]
        self.assertEqual(state["run_count"], 2)
        self.assertEqual(state["last_run_at"], "2026-12-23T12:30:00Z")

    def test_another_holder_of_the_one_writer_lease_means_no_tick_runs(self):
        asked, approved, own, reg = self.world.register()
        leases = runner.LocalLeases(self.data, now=at(T0 + timedelta(minutes=10)))
        held = leases.take_lease(CLIENT, core.LEASE_NAME, "other-writer", 600)
        self.assertIsNotNone(held)
        self.assertEqual(held["until"], "2026-12-23T12:20:00Z")

        skipped = self.world.run_once(T0 + timedelta(minutes=15))
        self.assertFalse(skipped["ran"])
        self.assertEqual(skipped["reason"], "lease_held")
        self.assertEqual(tick_invocations(self.ticks), [])
        self.assertEqual(core.read_state(self.data)[CLIENT]["run_count"], 0)
        stored = json.loads(self.lease_path().read_text(encoding="utf-8"))
        self.assertEqual((stored["holder"], stored["epoch"]), ("other-writer", 1))

        after_expiry = self.world.run_once(T0 + timedelta(minutes=30))
        self.assertTrue(after_expiry["ran"])
        self.assertEqual(after_expiry["missed_windows"], 1)
        self.assertTrue(after_expiry["caught_up_once"])
        self.assertEqual(len(tick_invocations(self.ticks)), 1)
        stored = json.loads(self.lease_path().read_text(encoding="utf-8"))
        self.assertTrue(stored["holder"].startswith("run-"))
        self.assertEqual(stored["epoch"], 2)
        self.assertEqual(stored["until"], "2026-12-23T12:30:00Z")

    def test_local_lease_follows_f04_one_writer_rules(self):
        now = [T0]
        leases = runner.LocalLeases(self.data, now=lambda: now[0])
        first = leases.take_lease(CLIENT, core.LEASE_NAME, "run-1", 300)
        runner.check_lease(first)
        self.assertEqual((first["epoch"], first["until"]), (1, "2026-12-23T12:05:00Z"))
        self.assertIsNone(leases.take_lease(CLIENT, core.LEASE_NAME, "run-2", 300))
        renewed = leases.take_lease(CLIENT, core.LEASE_NAME, "run-1", 300)
        self.assertEqual(renewed["epoch"], 1)
        now[0] = T0 + timedelta(minutes=6)
        taken = leases.take_lease(CLIENT, core.LEASE_NAME, "run-2", 300)
        self.assertEqual((taken["epoch"], taken["holder"]), (2, "run-2"))
        leases.give_back(first)  # an old holder's give-back changes nothing
        stored = json.loads(self.lease_path().read_text(encoding="utf-8"))
        self.assertEqual((stored["holder"], stored["epoch"], stored["until"]),
                         ("run-2", 2, "2026-12-23T12:11:00Z"))
        leases.give_back(taken)
        stored = json.loads(self.lease_path().read_text(encoding="utf-8"))
        self.assertEqual(stored["until"], "2026-12-23T12:06:00Z")
        later = leases.take_lease(CLIENT, core.LEASE_NAME, "run-3", 300)
        self.assertEqual(later["epoch"], 3)
        with self.assertRaises(shapes.NoClient):
            leases.take_lease("", core.LEASE_NAME, "run-4", 300)
        with self.assertRaises(shapes.Refusal):
            leases.take_lease(CLIENT, core.LEASE_NAME, "run-4", 0)


class TestCatchUpOnce(A3Base):
    def test_missed_windows_are_caught_up_once_and_never_replayed_many_times(self):
        asked, approved, own, reg = self.world.register()
        late = self.world.run_once(T0 + timedelta(hours=1, minutes=7))
        self.assertTrue(late["ran"])
        self.assertEqual(late["window_at"], "2026-12-23T13:00:00Z")
        self.assertEqual(late["ran_at"], "2026-12-23T13:07:00Z")
        self.assertEqual(late["missed_windows"], 3)  # 12:15, 12:30, 12:45 were missed; 13:00 is this one
        self.assertTrue(late["caught_up_once"])
        self.assertIn("Caught up once after 3 missed window(s)", late["line"])
        self.assertEqual(len(tick_invocations(self.ticks)), 1)
        state = core.read_state(self.data)[CLIENT]
        self.assertEqual(state["missed_windows"], 3)
        self.assertEqual(len(state["runs"]), 1)
        self.assertEqual(state["last_window_ts"],
                         int(datetime(2026, 12, 23, 13, 0, 0, tzinfo=timezone.utc).timestamp()))

        for moment in (T0 + timedelta(hours=1, minutes=7, seconds=30),
                       T0 + timedelta(hours=1, minutes=8),
                       T0 + timedelta(hours=1, minutes=14, seconds=59)):
            skipped = self.world.run_once(moment)
            self.assertFalse(skipped["ran"], moment)
            self.assertEqual(skipped["reason"], "not_due")
        self.assertEqual(len(tick_invocations(self.ticks)), 1)

        on_time = self.world.run_once(T0 + timedelta(hours=1, minutes=15, seconds=5))
        self.assertTrue(on_time["ran"])
        self.assertEqual(on_time["missed_windows"], 0)
        self.assertFalse(on_time["caught_up_once"])
        self.assertEqual(len(tick_invocations(self.ticks)), 2)
        state = core.read_state(self.data)[CLIENT]
        self.assertEqual(state["run_count"], 2)
        self.assertEqual(state["missed_windows"], 3)

        # Three days off: 287 windows fell inside the gap, one tick catches all of them up once.
        jump = T0 + timedelta(days=3, hours=1)
        long_gap = self.world.run_once(jump)
        self.assertTrue(long_gap["ran"])
        self.assertEqual(long_gap["missed_windows"], 286)
        self.assertTrue(long_gap["caught_up_once"])
        self.assertIn("Caught up once after 286 missed window(s)", long_gap["line"])
        self.assertEqual(len(tick_invocations(self.ticks)), 3)
        state = core.read_state(self.data)[CLIENT]
        self.assertEqual(state["missed_windows"], 289)
        self.assertEqual(len(state["runs"]), 3)

        backwards = self.world.run_once(T0)
        self.assertFalse(backwards["ran"])
        self.assertEqual(backwards["reason"], "not_due")
        self.assertEqual(len(tick_invocations(self.ticks)), 3)

    def test_a_failed_tick_is_recorded_and_only_the_next_window_tries_again(self):
        asked, approved, own, reg = self.world.register()
        set_tick_exit(self.ticks, 1)
        failed = self.world.run_once(T0 + timedelta(minutes=15))
        self.assertTrue(failed["ran"])
        self.assertEqual(failed["result"], "failed")
        self.assertEqual(failed["exit_code"], 1)
        self.assertEqual(failed["ran_at"], "2026-12-23T12:15:00Z")
        self.assertIn("The tick failed at 2026-12-23T12:15:00Z (exit 1)", failed["line"])
        state = core.read_state(self.data)[CLIENT]
        self.assertEqual((state["last_result"], state["last_exit_code"], state["run_count"]), ("failed", 1, 1))
        self.assertEqual(len(tick_invocations(self.ticks)), 1)

        skipped = self.world.run_once(T0 + timedelta(minutes=15, seconds=10))
        self.assertFalse(skipped["ran"])
        self.assertEqual(len(tick_invocations(self.ticks)), 1)

        set_tick_exit(self.ticks, 0)
        recovered = self.world.run_once(T0 + timedelta(minutes=30))
        self.assertTrue(recovered["ran"])
        self.assertEqual(recovered["result"], "ok")
        self.assertEqual(len(tick_invocations(self.ticks)), 2)
        self.assertEqual(core.read_state(self.data)[CLIENT]["run_count"], 2)

    def test_a_missing_or_unset_tick_script_is_recorded_as_a_failed_run(self):
        missing_world = World(self.tmp / "missing")
        asked, approved, own, reg = missing_world.register(tick_script=missing_world.tmp / "no-such-tick.py")
        failed = missing_world.run_once(T0 + timedelta(minutes=15))
        self.assertTrue(failed["ran"])
        self.assertEqual(failed["result"], "failed")
        self.assertIsNotNone(failed["exit_code"])
        self.assertIn("The tick failed at 2026-12-23T12:15:00Z", failed["line"])
        state = core.read_state(missing_world.data)[CLIENT]
        self.assertEqual((state["last_result"], state["last_run_at"]), ("failed", "2026-12-23T12:15:00Z"))

        broken_world = World(self.tmp / "broken")
        asked, approved, own, reg = broken_world.register(python=broken_world.tmp / "no-such-python")
        broken = broken_world.run_once(T0 + timedelta(minutes=15))
        self.assertTrue(broken["ran"])
        self.assertEqual(broken["result"], "failed")
        self.assertIsNone(broken["exit_code"])
        self.assertIn("could not be started", broken["line"])

        unset_world = World(self.tmp / "unset")
        asked, approved, own, reg = unset_world.register(tick_script=None)
        unmatched = unset_world.run_once(T0 + timedelta(minutes=15))
        self.assertTrue(unmatched["ran"])
        self.assertEqual(unmatched["result"], "failed")
        self.assertIsNone(unmatched["exit_code"])
        self.assertIn("no tick script is configured", unmatched["line"])


class TestYesStopsRun(A3Base):
    def test_a_taken_back_yes_stops_the_next_run_and_removes_the_job(self):
        asked, approved, own, reg = self.world.register()
        plist = self.home / "Library" / "LaunchAgents" / "com.blackceo.ultimate-funnel-ai.checks.client-a.plist"
        self.assertTrue(plist.is_file())
        own.revoke(approved["approval_id"], client_id=CLIENT)
        result = self.world.run_once(T0 + timedelta(minutes=15))
        self.assertFalse(result["ran"])
        self.assertEqual(result["reason"], "yes_gone")
        self.assertIn(str(plist), result["removed"])
        self.assertFalse(plist.exists())
        self.assertEqual(tick_invocations(self.ticks), [])
        self.assertNotIn(CLIENT, core.read_state(self.data))
        self.assertIn("checks run when you ask", result["line"])

    def test_an_expired_yes_stops_the_next_run_and_removes_the_job(self):
        asked, approved, own, reg = self.world.register(
            expires_at=local.time_text(T0 + timedelta(minutes=20)))
        plist = self.home / "Library" / "LaunchAgents" / "com.blackceo.ultimate-funnel-ai.checks.client-a.plist"
        self.assertTrue(plist.is_file())
        result = self.world.run_once(T0 + timedelta(hours=1))
        self.assertFalse(result["ran"])
        self.assertEqual(result["reason"], "yes_gone")
        self.assertIn(str(plist), result["removed"])
        self.assertFalse(plist.exists())
        self.assertEqual(tick_invocations(self.ticks), [])
        self.assertIn("expired", result["line"])
        self.assertIn("checks run when you ask", result["line"])

    def test_the_schedule_code_makes_no_model_or_network_call(self):
        for path in sorted(SKILL_DIR.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            for forbidden in ("urllib", "requests", "socket", "http.client", "openai",
                              "anthropic", "litellm", "9router", "model_connection"):
                self.assertNotIn(forbidden, source, f"{path.name} must not carry {forbidden}")


if __name__ == "__main__":
    unittest.main()
