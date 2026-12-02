"""Skill 75 v2.9.220: a provider busy refusal never uses up a try; pictures are paced.

Live defect (a client box, 2026-12-02): Agnes picture refusals
``rate_limit_exceeded`` (HTTP 429, nothing made, nothing charged) counted
against the logical key's try budget, so after a burst the agent could not
retry the same picture and invented new keys (``segment-1-end-r2``) that the
readers never find. Now:

1. a busy / rate-limit refusal is recorded as ``provider_busy`` and never
   consumes the retry cap, the ordinal or the retry cost (only real attempts do);
2. ``dispatch_image`` paces itself: one picture call at a time per run, spaced,
   and a busy answer backs off (doubling, jittered, never under Retry-After);
3. (readers: see intake_preflight/test_agnes_retry_names_r3.py);
4. the envelope and the runbook say: wait, then the SAME logical key with a NEW
   attempt id.

Zero network, zero spend: a fake transport, a fake clock, a fake key.

Run: python3 scripts/core/agnes_dispatch/test_agnes_busy_s75_r3.py

(999 repo-root copy: the guard is this folder's conftest.py, as for test_agnes_dispatch.py.)
"""
from __future__ import annotations
import http.server
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))                     # core/

import agnes_dispatch.agnes_dispatch as A   # noqa: E402
import spend_ledger as L                     # noqa: E402

FAKE_KEY = "cpk-FAKE-KEY-r3-never-a-real-key"
PNG = b"\x89PNG\r\n\x1a\nFAKE-PNG-BYTES"
PIC_URL = "https://cdn.example.invalid/still.png"
RATE_LIMIT = {"error": {"code": "rate_limit_exceeded", "message": "rpm"}}
OK_REPLY = {"data": [{"url": PIC_URL, "b64_json": None}]}


class Clock:
    """One fake clock for the wall, the monotonic clock and the sleeper."""

    def __init__(self):
        self.t = 1000.0
        self.sleeps = []

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.sleeps.append(float(seconds))
        self.t += float(seconds)


class FakeAgnes:
    def __init__(self, answers=None):
        self.answers = [tuple(a) for a in (answers or [])]
        self.posts = 0
        self.in_flight = 0
        self.max_in_flight = 0
        self._lock = threading.Lock()

    def __call__(self, method, url, key, body):
        method = str(method).upper()
        if method == "DOWNLOAD":
            return 200, PNG
        assert method == "POST", method
        with self._lock:
            self.posts += 1
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            threading.Event().wait(0.01)           # let a rival thread overlap
            return self.answers.pop(0) if self.answers else (200, OK_REPLY)
        finally:
            with self._lock:
                self.in_flight -= 1


class Quota:
    def __init__(self):
        self.rows = []

    def reserve(self, kind=None, units=None, run_id=None, logical_key=None):
        self.rows.append(("reserve", logical_key))
        return {"outcome": "ok", "row_id": len(self.rows)}

    def settle(self, row_id, outcome, seconds_used=None):
        self.rows.append(("settle", row_id, outcome))

    def state_path(self):
        return os.path.join(tempfile.gettempdir(), "never-used.sqlite3")


def card_receipt():
    return {"answers": {"video_style": "2D Hand-Painted", "audio_style": "Soul Ballad",
                        "length": "60 seconds", "video_model": "MiniMax H3 768P"},
            "who": "trevor", "at": "2026-10-13T00:00:00Z",
            "agnes": {"answer": "yes", "at": "2026-10-13T00:00:00Z"}}


class Run:
    def __init__(self, root, repair_cap=2):
        self.root = root
        self.save = os.path.join(root, "work")
        os.makedirs(self.save)
        self.ledger = os.path.join(root, "control", "spend.sqlite3")
        os.makedirs(os.path.dirname(self.ledger))
        L.init_run(self.ledger, "run-t", 100, repair_cap=repair_cap)

    def rows(self, key=None):
        conn = sqlite3.connect(self.ledger)
        try:
            q = ("SELECT logical_key,attempt_id,state,final_outcome,outcome_class,"
                 "attempt_no,actual_cost FROM jobs")
            if key:
                return conn.execute(q + " WHERE logical_key=? ORDER BY created_at, "
                                    "attempt_id", (key,)).fetchall()
            return conn.execute(q).fetchall()
        finally:
            conn.close()

    def events(self):
        conn = sqlite3.connect(self.ledger)
        try:
            return conn.execute("SELECT kind,status,payload_json FROM events").fetchall()
        finally:
            conn.close()

    def repairs_used(self):
        return L.summary(self.ledger, "run-t")["evidence"]["repairs_used"]

    def image(self, transport, clock, key="keyframe-seg-1-end", attempt="a1", **kw):
        args = dict(save_dir=self.save, ledger_db=self.ledger, run_id="run-t",
                    logical_key=key, attempt_id=attempt,
                    prompt="A quiet kitchen at dawn.", quota=Quota(),
                    key=FAKE_KEY, transport=transport, sleep=clock.sleep,
                    clock=clock, wall=clock, jitter=lambda: 0.0)
        args.update(kw)
        return A.dispatch_image({"card_receipt": card_receipt()}, **args)


class BusyNeverUsesATry(unittest.TestCase):
    def test_busy_refusals_never_use_up_the_retry_cap(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock = Run(d, repair_cap=2), Clock()
            # nine busy refusals on ONE logical key: four times the cap
            for i in range(1, 10):
                fake = FakeAgnes([(429, RATE_LIMIT)] * 5)
                env = run.image(fake, clock, attempt="a%d" % i)
                self.assertEqual(env["outcome"], "waiting", env)
                self.assertEqual(env["reason_code"], "AGNES_RATE_LIMITED", env)
                self.assertIs(env["evidence"]["provider_busy"], True)
                self.assertIs(env["evidence"]["counted_as_attempt"], False)
                self.assertEqual(env["evidence"]["retry_same_logical_key"],
                                 "keyframe-seg-1-end")
            self.assertEqual(run.repairs_used(), 0)
            # ... and the same key still goes through, as the FIRST attempt
            env = run.image(FakeAgnes(), clock, attempt="a10")
            self.assertEqual(env["outcome"], "ok", env)
            rows = run.rows("keyframe-seg-1-end")
            self.assertEqual(len(rows), 10)
            self.assertEqual(sum(1 for r in rows if r[4] == "provider_busy"), 9)
            real = [r for r in rows if r[4] != "provider_busy"]
            self.assertEqual(len(real), 1, rows)
            self.assertEqual(real[0][5], 1, rows)               # attempt_no 1: no repair spent
            self.assertEqual(run.repairs_used(), 0)

    def test_busy_is_recorded_as_busy_not_as_a_failure(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock = Run(d), Clock()
            env = run.image(FakeAgnes([(429, RATE_LIMIT)] * 5), clock)
            row = run.rows()[0]
            self.assertEqual((row[2], row[3], row[4], row[6]),
                             ("reconciled", "failed", "provider_busy", 0), row)
            kinds = run.events()
            self.assertEqual([k[0] for k in kinds], ["provider_busy"], kinds)
            body = json.loads(kinds[0][2])
            self.assertEqual((body["http_status"], body["vendor_code"], body["charged"]),
                             (429, "rate_limit_exceeded", False), body)
            summary = L.summary(run.ledger, "run-t")["evidence"]
            self.assertEqual(summary["outcomes_by_class"].get("provider_busy"), 1, summary)
            self.assertEqual(summary["actual_cost"], 0)
            self.assertIn("SAME logical key", env["next_action"])
            self.assertIn("NEW attempt id", env["next_action"])
            self.assertIn("never invent a new logical key", env["next_action"].lower())

    def test_the_quota_unit_is_given_back_on_busy(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock, quota = Run(d), Clock(), Quota()
            run.image(FakeAgnes([(429, RATE_LIMIT)] * 5), clock, quota=quota)
            self.assertEqual(quota.rows[-1], ("settle", 1, "failed"), quota.rows)

    def test_real_failures_still_use_the_budget(self):
        """Only REAL attempts count: a vendor 400 three times then REPAIR_CAP."""
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock = Run(d, repair_cap=2), Clock()
            bad = (400, {"error": {"code": "invalid_prompt", "message": "no"}})
            outcomes = []
            for i in range(1, 5):
                env = run.image(FakeAgnes([bad]), clock, attempt="a%d" % i)
                outcomes.append((env["outcome"], env["reason_code"]))
            self.assertEqual(outcomes[0][1], "invalid_prompt", outcomes)
            self.assertEqual(outcomes[3], ("rejected", "REPAIR_CAP"), outcomes)

    def test_a_busy_between_real_attempts_does_not_change_the_category(self):
        """A succeeded picture, then a busy refusal, then a retake: the retake
        is still a creative retake (needs its authorization); busy never
        launders it into a plain failed-job retry."""
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock = Run(d), Clock()
            self.assertEqual(run.image(FakeAgnes(), clock, attempt="a1")["outcome"], "ok")
            busy = run.image(FakeAgnes([(429, RATE_LIMIT)] * 5), clock, attempt="a2")
            self.assertIn(busy["outcome"], ("waiting", "rejected"), busy)
            env = run.image(FakeAgnes(), clock, attempt="a3")
            self.assertEqual(env["reason_code"], "MISSING_AUTH_REF", env)

    def test_busy_on_a_503_or_a_busy_vendor_code(self):
        for status, payload in ((503, {"error": {"code": "video_queue_full"}}),
                                (400, {"error": {"code": "server_busy"}}),
                                (500, {"error": {"code": "Overloaded"}})):
            with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
                run, clock = Run(d), Clock()
                env = run.image(FakeAgnes([(status, payload)] * 5), clock)
                self.assertIs(env["evidence"].get("provider_busy"), True, (status, env))
                self.assertEqual(run.rows()[0][4], "provider_busy")

    def test_the_account_answers_are_never_busy(self):
        self.assertFalse(A.is_busy_refusal(402, {"error": {"code": "rate_limit"}}))
        self.assertFalse(A.is_busy_refusal(401, {}))
        self.assertFalse(A.is_busy_refusal(403, {}))
        self.assertFalse(A.is_busy_refusal(200, RATE_LIMIT))
        self.assertFalse(A.is_busy_refusal(400, {"error": {"code": "invalid_prompt"}}))
        self.assertTrue(A.is_busy_refusal(429, {}))
        self.assertTrue(A.is_busy_refusal(429, RATE_LIMIT))

    def test_a_blank_attempt_id_is_minted_by_the_ledger_and_used(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock = Run(d), Clock()
            env = run.image(FakeAgnes(), clock, attempt="")
            self.assertEqual(env["outcome"], "ok", env)
            self.assertTrue(env["attempt_id"].startswith("att-0001-"), env)
            self.assertEqual(run.rows()[0][1], env["attempt_id"])

    def test_a_blank_attempt_id_after_busy_mints_a_new_one(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock = Run(d), Clock()
            first = run.image(FakeAgnes([(429, RATE_LIMIT)] * 5), clock, attempt="")
            second = run.image(FakeAgnes(), clock, attempt="")
            self.assertEqual(second["outcome"], "ok", second)
            self.assertNotEqual(first["attempt_id"], second["attempt_id"])


class LedgerRelease(unittest.TestCase):
    """spend_ledger.release_busy itself."""

    def _planned(self, d, attempt="a1", key="k1"):
        run = Run(d)
        digest = L.digest_request({"x": 1})
        self.assertEqual(L.plan(run.ledger, "run-t", key, attempt, digest, 0)["outcome"], "ok")
        self.assertEqual(L.reserve(run.ledger, "run-t", key, attempt)["outcome"], "ok")
        return run, digest

    def test_busy_takes_no_ordinal_and_no_repair(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, digest = self._planned(d)
            self.assertEqual(L.release_busy(run.ledger, "run-t", "k1", "a1",
                                            vendor_status=429)["outcome"], "ok")
            for n in range(2, 8):                         # far past repair_cap=2
                p = L.plan(run.ledger, "run-t", "k1", "a%d" % n, digest, 0)
                self.assertEqual(p["outcome"], "ok", p)
                self.assertEqual(p["evidence"]["attempt_no"], 1, p)
                self.assertEqual(p["evidence"]["repairs_used"], 0, p)
                self.assertEqual(L.reserve(run.ledger, "run-t", "k1", "a%d" % n)["outcome"], "ok")
                self.assertEqual(L.release_busy(run.ledger, "run-t", "k1", "a%d" % n,
                                                vendor_status=429)["outcome"], "ok")
            self.assertEqual(run.repairs_used(), 0)

    def test_an_accepted_job_cannot_be_released_as_busy(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, _digest = self._planned(d)
            self.assertEqual(L.mark_submitted(run.ledger, "run-t", "k1", "a1",
                                              "task-9")["outcome"], "ok")
            out = L.release_busy(run.ledger, "run-t", "k1", "a1", vendor_status=429)
            self.assertEqual((out["outcome"], out["reason_code"]),
                             ("rejected", "BAD_TRANSITION"), out)

    def test_a_job_is_released_once(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, _digest = self._planned(d)
            self.assertEqual(L.release_busy(run.ledger, "run-t", "k1", "a1")["outcome"], "ok")
            again = L.release_busy(run.ledger, "run-t", "k1", "a1")
            self.assertEqual(again["reason_code"], "BAD_TRANSITION", again)

    def test_an_unknown_job_is_named(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run = Run(d)
            self.assertEqual(L.release_busy(run.ledger, "run-t", "nope", "a1")["reason_code"],
                             "NO_SUCH_JOB")

    def test_busy_never_changes_the_retry_category_after_a_failure(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, digest = self._planned(d)
            L.release_busy(run.ledger, "run-t", "k1", "a1", vendor_status=429)
            p = L.plan(run.ledger, "run-t", "k1", "a2", digest, 0)
            self.assertEqual(p["evidence"]["retry_category"], "initial", p)   # not a retry



class VideoBusyToo(unittest.TestCase):
    def test_a_video_busy_refusal_does_not_use_a_try_either(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock = Run(d, repair_cap=1), Clock()
            pool = os.path.join(d, "quota")
            prompt = ("The character stands in the kitchen, breathing hard, "
                      "morning light cutting across her face. ") * 160
            req = {"card_receipt": card_receipt(),
                   "storyboard": {"shots": [{"shot_id": "s1", "status": "storyboard_approved"}],
                                  "review": {"outcome": "pass"}}}
            for i in range(1, 5):
                fake = FakeAgnes([(429, RATE_LIMIT)] * 8)
                env = A.dispatch_video(
                    req, save_dir=run.save, ledger_db=run.ledger, run_id="run-t",
                    logical_key="seg-1", attempt_id="v%d" % i, prompt=prompt,
                    quota=Quota(), key=FAKE_KEY, transport=fake, sleep=clock.sleep,
                    clock=clock, pool_dir=pool,
                    first_frame="https://cdn.example.invalid/s.png")
                self.assertEqual(env["reason_code"], "AGNES_RATE_LIMITED", env)
            self.assertEqual(run.repairs_used(), 0)
            self.assertEqual({r[4] for r in run.rows("seg-1")}, {"provider_busy"})


class Pacing(unittest.TestCase):
    def test_the_second_picture_waits_the_pace_gap(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock = Run(d), Clock()
            run.image(FakeAgnes(), clock, key="keyframe-seg-1-start")
            self.assertEqual(clock.sleeps, [])                       # the first never waits
            clock.t += 0.5
            run.image(FakeAgnes(), clock, key="keyframe-seg-1-end")
            self.assertEqual(clock.sleeps, [A.IMAGE_PACE_S - 0.5], clock.sleeps)

    def test_parallel_callers_are_lined_up_one_at_a_time(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run = Run(d)
            fake = FakeAgnes()
            results = {}

            def go(i):
                results[i] = run.image(fake, Clock(), key="keyframe-seg-%d-start" % i,
                                       sleep=lambda s: None, pace_s=0.0)
            threads = [threading.Thread(target=go, args=(i,)) for i in range(1, 6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
            self.assertEqual(sorted(r["outcome"] for r in results.values()), ["ok"] * 5,
                             results)
            self.assertEqual(fake.max_in_flight, 1)           # never two at once
            self.assertEqual(fake.posts, 5)

    def test_a_busy_answer_backs_off_then_the_same_call_goes_again(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock = Run(d), Clock()
            fake = FakeAgnes([(429, RATE_LIMIT), (429, RATE_LIMIT)])   # then success
            env = run.image(fake, clock)
            self.assertEqual(env["outcome"], "ok", env)
            self.assertEqual(fake.posts, 3)
            self.assertEqual(clock.sleeps, [8.0, 16.0], clock.sleeps)   # doubling, jitter 0
            self.assertEqual(run.rows()[0][4], "")                      # a real, accepted attempt
            self.assertEqual(run.repairs_used(), 0)

    def test_retry_after_is_a_floor_and_jitter_is_added(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock = Run(d), Clock()
            told = (429, dict(RATE_LIMIT, _retry_after="30"))
            fake = FakeAgnes([told, told])
            env = run.image(fake, clock, jitter=lambda: 1.0)
            self.assertEqual(env["outcome"], "ok", env)
            self.assertEqual(clock.sleeps, [30 * 1.25, 30 * 1.25], clock.sleeps)

    def test_backoff_schedule_caps_and_never_goes_under_retry_after(self):
        zero = lambda: 0.0                                           # noqa: E731
        self.assertEqual([A.busy_delay_s(i, None, zero) for i in range(1, 7)],
                         [8.0, 16.0, 32.0, 64.0, 120.0, 120.0])
        self.assertEqual(A.busy_delay_s(1, 45, zero), 45)
        self.assertEqual(A.busy_delay_s(1, 400, lambda: 0.0), 400)   # the vendor's word
        self.assertGreaterEqual(A.busy_delay_s(2, 5, lambda: 0.3), 16.0)
        self.assertEqual(A.retry_after_s({"_retry_after": "7"}), 7.0)
        self.assertEqual(A.retry_after_s({"error": {"retry_after": 3}}), 3.0)
        self.assertIsNone(A.retry_after_s({"_retry_after": "Wed, 21 Oct"}))
        self.assertIsNone(A.retry_after_s(None))

    def test_a_busy_answer_holds_every_other_caller_back(self):
        with tempfile.TemporaryDirectory(prefix="agnes-busy-") as d:
            run, clock = Run(d), Clock()
            run.image(FakeAgnes([(429, dict(RATE_LIMIT, _retry_after="40"))] * 5), clock,
                      key="keyframe-seg-1-start", attempt="a1")
            before = clock.t
            run.image(FakeAgnes(), clock, key="keyframe-seg-1-end", attempt="a1")
            self.assertGreaterEqual(clock.t - before, 40.0)          # not_before honored


class RetryAfterHeader(unittest.TestCase):
    def test_default_transport_keeps_the_retry_after_header(self):
        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                body = json.dumps(RATE_LIMIT).encode()
                self.send_response(429)
                self.send_header("Retry-After", "7")
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            status, payload = A.default_transport(
                "POST", "http://127.0.0.1:%d/v1/images/generations" % srv.server_port,
                FAKE_KEY, {"prompt": "x"})
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(status, 429)
        self.assertEqual(payload["error"]["code"], "rate_limit_exceeded")
        self.assertEqual(A.retry_after_s(payload), 7.0)
        self.assertTrue(A.is_busy_refusal(status, payload))


def _arm_guard():
    """The pytest autouse guard (conftest.py), for a script-style run."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "agnes_dispatch_conftest", os.path.join(HERE, "conftest.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.arm()


if __name__ == "__main__":
    _arm_guard()
    unittest.main()
