"""M14 and M15 together: the person's way from the first question to the first picture request.

Every step goes through bin/presentation-999: the interview is answered from a made-up Claude
Code session record, --complete ends it, and --start makes the run and starts the new builder.
Pretend: the session record, the writer and the picture service. The last two are the fakes of
the builder's own start test (scripts/runner/tests/start_run). The switch between the engines is
not set. No key, no network, no real home folder.

Run: python3 -I .claude/skills/signature-presentation/tests/test_999_interview_to_start.py
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "scripts"
sys.path[:0] = [str(TESTS), str(SCRIPTS / "runner" / "tests" / "start_run")]

import test_999_interview_finish as finish  # noqa: E402

TOPIC = "How busy founders get their week back.\n\nIt starts with one quiet hour on Monday."
CHOICES = {"goal": "book_call", "duration_min": "10"}

# The 999 door builds its own writer client, so it gets the same pretend writer.
DOOR_FAKES = '''
from runner import writer_client
from runner.doors import claude
_FakeWriter.box = writer_client.Box(kind="claude-code", deepseek_key="pretend")
claude.claude_code_client = lambda **options: _FakeWriter()
'''


class InterviewToStartTests(unittest.TestCase):
    # Borrowed, not inherited: that file runs its own tests.
    door, ledger, next_question = (finish.InterviewFinishTests.door, finish.InterviewFinishTests.ledger,
                                   finish.InterviewFinishTests.next_question)

    def setUp(self):
        finish.InterviewFinishTests.setUp(self)
        self.addCleanup(self.stop_builder)

    def answer(self, doc, turn):
        """The person types or picks one answer; the session hands it on."""
        qid, labels = doc["question_id"], doc.get("value_labels") or {}
        words = TOPIC if qid == "topic" else str(
            labels.get(CHOICES[qid], CHOICES[qid]) if qid in CHOICES
            else finish.InterviewFinishTests.choose(doc)[1])
        if turn % 2 or qid == "topic":
            self.record.typed(words)
        else:
            self.record.pick(doc["prompt"], words)
        done = self.door("--answer", qid, words)
        self.assertEqual(done.returncode, 0, (qid, done.stdout, done.stderr))

    def front(self, mode, *args, **env):
        return subprocess.run(
            [finish.PY, str(finish.DOOR), mode, "--project-dir", str(self.project), "--run-dir", str(self.run), *args],
            capture_output=True, text=True, cwd=self.project, env={**self.env, **env}, timeout=120)

    def refused(self, done, words):
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn(words, done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertFalse((self.run / "RUN.json").exists())
        self.assertFalse((self.run / ".engine.pid").exists())

    def stop_builder(self):
        # The twin goes first, so it cannot start the builder again.
        for name in ("watchdog.pid", ".engine.pid"):
            try:
                group = int((self.run / name).read_text())
                for _ in range(100):  # until the whole group is gone
                    os.killpg(group, signal.SIGKILL)
                    time.sleep(0.05)
            except (OSError, ValueError):
                pass

    def pretend_services(self):
        """The environment --start runs in: pretend writer, picture service and notices."""
        from test_start_makes_run import FAKES
        root = Path(self._tmp.name)
        for folder in ("fakes", "bin"):
            (root / folder).mkdir()
        (root / "fakes" / "sitecustomize.py").write_text(FAKES + DOOR_FAKES, encoding="utf-8")
        for name in ("osascript", "notify-send"):  # no notice reaches this computer's screen
            (root / "bin" / name).write_text("#!/bin/sh\n", encoding="utf-8")
            (root / "bin" / name).chmod(0o755)
        self.pictures = root / "pictures.jsonl"
        return {"PATH": f"{root / 'bin'}{os.pathsep}{self.env['PATH']}",
                "PYTHONPATH": f"{root / 'fakes'}{os.pathsep}{SCRIPTS}", "FAKEKIE_LOG": str(self.pictures),
                "DSAF_GOVERNOR_DIR": str(root / "counter"), "KIE_API_KEY": "not-a-real-key"}

    def test_a_finished_interview_starts_the_builder_up_to_the_first_picture_request(self):
        for turn in range(90):
            doc = self.next_question()
            if doc.get("status") == "complete":
                break
            self.answer(doc, turn)
        done = self.door("--complete")
        self.assertEqual((done.returncode, json.loads(done.stdout).get("status")), (0, "complete"), done.stderr)

        # Looking and deciding never make the run: only --start does.
        self.refused(self.front("--status"), "not a run yet")
        self.refused(self.front("--decide", "--id", "x", "--unit", "y", "--choice", "A"), "not a run yet")

        # An unsigned record is refused with its own true reason.
        path = self.run / "working" / "interview" / "intake_transcript.json"
        signed = path.read_text(encoding="utf-8")
        path.write_text(json.dumps({**json.loads(signed), "driver_signature": ""}), encoding="utf-8")
        self.refused(self.front("--start"), "could not be signed on this computer")
        path.write_text(signed, encoding="utf-8")

        started = self.front("--start", **self.pretend_services())
        log = self.run / "runner.log"
        self.assertEqual(started.returncode, 0,
                         started.stderr + (log.read_text(encoding="utf-8") if log.is_file() else ""))
        self.assertIn("progress", json.loads(started.stdout))
        end = time.monotonic() + 120
        while not (self.pictures.is_file() and self.pictures.read_text(encoding="utf-8").strip()):
            self.assertLess(time.monotonic(), end, "no picture was asked for\n" + log.read_text(encoding="utf-8"))
            time.sleep(0.2)
        first = json.loads(self.pictures.read_text(encoding="utf-8").splitlines()[0])
        self.assertTrue(first["model"] and first["prompt_len"], first)

        run = json.loads((self.run / "RUN.json").read_text(encoding="utf-8"))
        self.assertEqual((run["title"], run["asked"], run["deliverables"]),
                         (finish.TEXT_ANSWER["title"], ["plan", "deck", "speech"], ["script"]))
        self.assertEqual(json.loads((self.run / "plan" / "intake.json").read_text(encoding="utf-8")),
                         json.loads((self.run / "working" / "copy" / "intake.json").read_text(encoding="utf-8")))
        self.assertEqual(self.ledger()["entries"]["topic"]["value"], TOPIC)

    def test_an_unfinished_interview_starts_nothing(self):
        self.answer(self.next_question(), 0)
        self.refused(self.front("--start"), "not a run yet. Finish the questions first")


if __name__ == "__main__":
    unittest.main(verbosity=2)
