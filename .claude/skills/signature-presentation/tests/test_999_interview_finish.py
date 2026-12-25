"""M15: an interview done only through bin/presentation-999 finishes when the
answers come from the person's own Claude Code session record.

Made-up session records live in an empty config folder in a temporary home.
Typed answers are rows a person typed; picked answers are AskUserQuestion
tool-result rows paired with the assistant's tool_use row. The helper (this
test) passes the person's label words to --answer; the command must take the
message from the record, never from the command line alone.

Run: python3 -I .claude/skills/signature-presentation/tests/test_999_interview_finish.py
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = TESTS_DIR.parent
DOOR = SKILL_DIR / "bin" / "presentation-999"
PY = sys.executable

SID1 = "11111111-1111-4111-8111-111111111111"
SID2 = "22222222-2222-4222-8222-222222222222"

PREF_VALUE = {
    "presentation_type": "from_scratch",
    "goal": "buy_offer",
    "duration_min": "45",
    "source_kind": "start_fresh",
    "people_in_pictures": "no_people",
    "signature_frame": "original",
    "picture_model": "sunburst",
    "run_mode": "standard",
    "pages_kind": "simple",
    "voice": "studio",
    "speech_speed_preference": "default",
    "pick_for_me": "no",
    "tone": "Teacher",
    "deliverables": "script",
}
TEXT_ANSWER = {
    "recipient_name": "Pat",
    "topic": "Grow a calm business",
    "audience": "Solo founders",
    "cta_action": "Book a call today",
    "extracted_substance": "Some notes",
    "image_links": "none",
    "client_notes": "Plain words please",
    "offer_name": "Calm Growth",
    "final_price": "$497",
    "payment_plan": "Paid in full",
    "vip_tier": "No VIP tier",
    "offer_stack": "Calm Growth course; buyers see a result in about 2 weeks",
    "time_to_result": "about 2 weeks",
    "proof": "Five client stories",
    "pain_points": "Too much to do",
    "story": "I started with no audience",
    "teaching_steps": "Plan, then make, then share",
    "title": "My Talk",
    "transformation_promise": "A calm plan they can follow",
    "named_methodology": "The Calm Method",
    "brand_primary": "none",
}


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def new_uuid():
    return str(uuid.uuid4())


class SessionRecord:
    def __init__(self, config, project, sid):
        folder = re.sub(r"[^A-Za-z0-9-]", "-", str(project.resolve()))
        self.path = config / "projects" / folder / f"{sid}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch()
        self.sid = sid

    def append(self, row):
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")

    def typed(self, text, ts=None):
        uid = new_uuid()
        self.append({
            "type": "user", "isSidechain": False,
            "origin": {"kind": "human"}, "promptSource": "typed",
            "uuid": uid, "timestamp": ts or now_iso(), "sessionId": self.sid,
            "message": {"role": "user", "content": text},
        })
        return uid

    def pick(self, question, answer, ts=None):
        uid, auid, tuid = new_uuid(), new_uuid(), new_uuid()
        ts = ts or now_iso()
        self.append({
            "type": "assistant", "isSidechain": False,
            "uuid": auid, "timestamp": ts, "sessionId": self.sid,
            "message": {"role": "assistant", "content": [{
                "type": "tool_use", "id": tuid, "name": "AskUserQuestion",
                "input": {"questions": [{
                    "question": question, "header": "Your deck",
                    "multiSelect": False,
                    "options": [{"label": answer, "description": "A choice"}],
                }]},
            }]},
        })
        self.append({
            "type": "user", "isSidechain": False,
            "uuid": uid, "timestamp": ts, "sessionId": self.sid,
            "sourceToolAssistantUUID": auid,
            "toolUseResult": {
                "questions": [{"question": question, "header": "Your deck",
                               "multiSelect": False,
                               "options": [{"label": answer,
                                            "description": "A choice"}]}],
                "answers": {question: answer}, "annotations": {},
            },
            "message": {"role": "user", "content": [{
                "type": "tool_result", "tool_use_id": tuid, "content": answer,
            }]},
        })
        return uid


class InterviewFinishTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.home = root / "home"
        self.config = self.home / ".claude"
        self.config.mkdir(parents=True)
        self.project = root / "project"
        self.project.mkdir()
        self.run = self.project / "presentation-runs" / "run1"
        self.record = SessionRecord(self.config, self.project, SID1)
        self.env = {
            "PATH": os.environ.get("PATH", ""), "HOME": str(self.home),
            "CLAUDE_CONFIG_DIR": str(self.config),
            "CLAUDE_CODE_SESSION_ID": SID1, "PYTHONDONTWRITEBYTECODE": "1",
        }

    def door(self, *args, env=None):
        return subprocess.run(
            [PY, str(DOOR), "--project-dir", str(self.project),
             "--run-dir", str(self.run), "--interview", *args],
            capture_output=True, text=True, cwd=self.project,
            env=env or self.env)

    def ledger(self):
        path = self.run / "working" / "interview" / "intake_ledger.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def inbound_rows(self):
        path = self.run / "working" / "interview" / "inbound_messages.jsonl"
        if not path.is_file():
            return []
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]

    def next_question(self):
        r = self.door("--next")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        doc = json.loads(r.stdout)
        return doc

    @staticmethod
    def choose(doc):
        qid = doc["question_id"]
        labels = doc.get("value_labels") or {}
        allowed = doc.get("allowed_values") or []
        kind = doc.get("kind", "text")
        if allowed and kind in ("enum", "look", "integer", "multi"):
            val = PREF_VALUE.get(qid, allowed[0])
            if val not in allowed:
                val = allowed[0]
            return val, str(labels.get(val, val))
        return TEXT_ANSWER.get(qid, f"Answer for {qid}"), TEXT_ANSWER.get(qid, f"Answer for {qid}")

    def answer_one(self, doc, mode, extra=()):
        _val, words = self.choose(doc)
        if mode == "typed":
            uid = self.record.typed(words)
        else:
            uid = self.record.pick(doc.get("prompt") or doc["question_id"], words)
        r = self.door("--answer", doc["question_id"], words, *extra)
        return r, uid, words

    # --- the whole interview ------------------------------------------------
    def test_person_typed_and_picked_answers_finish_the_interview(self):
        used_ids = []
        switched = False
        for i in range(90):
            doc = self.next_question()
            if doc.get("status") == "complete":
                break
            self.assertTrue(doc.get("question_id"), doc)
            if i == 3 and not switched:
                # The person comes back in a new session; the run keeps going.
                self.record = SessionRecord(self.config, self.project, SID2)
                self.env = {**self.env, "CLAUDE_CODE_SESSION_ID": SID2}
                switched = True
            mode = "typed" if i % 2 == 0 else "pick"
            r, uid, _words = self.answer_one(doc, mode)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            used_ids.append(uid)
        else:
            self.fail("interview did not end within 90 questions")

        done = self.door("--complete")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(json.loads(done.stdout).get("status"), "complete")

        entries = self.ledger().get("entries") or {}
        self.assertEqual(entries["presentation_type"]["value"], "from_scratch")
        rows = self.inbound_rows()
        self.assertEqual(len(rows), len(used_ids), rows)
        self.assertEqual({row["msg_id"] for row in rows}, set(used_ids))
        self.assertEqual(len({row["chat_id"] for row in rows}), 1, rows)
        stamped = {e.get("owner_msg_id") for e in entries.values()
                   if isinstance(e, dict) and e.get("owner_msg_id")}
        self.assertEqual(stamped, set(used_ids))

    def test_owner_msg_id_not_in_record_is_dropped_with_a_message(self):
        doc = self.next_question()
        r, uid, _w = self.answer_one(doc, "typed", extra=("--owner-msg-id", "fake-not-in-record"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("not in this session record", r.stderr)
        entry = (self.ledger().get("entries") or {})[doc["question_id"]]
        self.assertEqual(entry.get("owner_msg_id"), uid)
        self.assertNotIn("fake-not-in-record", [row["msg_id"] for row in self.inbound_rows()])

    # --- cheats ---------------------------------------------------------------
    def assert_refused_nothing_saved(self, doc, r):
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        entries = self.ledger().get("entries") or {}
        self.assertNotIn(doc["question_id"], entries)
        self.assertEqual(self.inbound_rows(), [])

    def test_made_up_answer_meets_no_person_message(self):
        doc = self.next_question()
        _val, words = self.choose(doc)
        self.record.typed("hello there")
        r = self.door("--answer", doc["question_id"], words)
        self.assert_refused_nothing_saved(doc, r)

    def test_answer_changed_by_helper_meets_no_match(self):
        doc = self.next_question()
        self.record.typed("A brand-new talk")
        r = self.door("--answer", doc["question_id"], "content_general")
        self.assert_refused_nothing_saved(doc, r)

    def test_same_message_used_twice_is_refused(self):
        doc = self.next_question()
        r, uid, words = self.answer_one(doc, "typed")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        doc2 = self.next_question()
        r2 = self.door("--answer", doc2["question_id"], words)
        self.assertNotEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        entries = self.ledger().get("entries") or {}
        self.assertNotIn(doc2["question_id"], entries)
        self.assertEqual([row["msg_id"] for row in self.inbound_rows()], [uid])

    def test_message_from_before_the_question_was_asked_is_refused(self):
        doc = self.next_question()
        asked = (self.ledger().get("asked_at") or {})[doc["question_id"]]
        before = (datetime.fromisoformat(asked) - timedelta(hours=1)).isoformat()
        _val, words = self.choose(doc)
        self.record.typed(words, ts=before)
        r = self.door("--answer", doc["question_id"], words)
        self.assert_refused_nothing_saved(doc, r)

    def test_id_not_in_record_with_no_matching_message_is_refused(self):
        doc = self.next_question()
        _val, words = self.choose(doc)
        self.record.typed("hello there")
        r = self.door("--answer", doc["question_id"], words,
                      "--owner-msg-id", "fake-not-in-record")
        self.assert_refused_nothing_saved(doc, r)

    def test_another_sessions_record_is_not_used(self):
        doc = self.next_question()
        _val, words = self.choose(doc)
        other = SessionRecord(self.config, self.project, SID2)
        other.typed(words)
        self.record.typed("hello there")
        r = self.door("--answer", doc["question_id"], words)
        self.assert_refused_nothing_saved(doc, r)

    def test_non_person_rows_are_refused(self):
        label = "A brand-new talk"
        def row(**kw):
            base = {"type": "user", "isSidechain": False, "uuid": new_uuid(),
                    "timestamp": now_iso(), "sessionId": SID1,
                    "message": {"role": "user", "content": label}}
            base.update(kw)
            return base
        variants = {
            "scheduled": row(isMeta=True, promptSource="system", scheduledTaskId="t1"),
            "sidechain": row(isSidechain=True, origin={"kind": "human"}, promptSource="typed"),
            "notification": row(origin={"kind": "task-notification"}, promptSource="system"),
            "compact": row(isCompactSummary=True),
            "assistant": {"type": "assistant", "isSidechain": False, "uuid": new_uuid(),
                          "timestamp": now_iso(), "sessionId": SID1,
                          "message": {"role": "assistant", "content": label}},
            "tool_output": row(message={"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "x1", "content": label}]}),
        }
        for name, bad in variants.items():
            with self.subTest(name=name):
                doc = self.next_question()
                qid = doc["question_id"]
                self.record.append(bad)
                r = self.door("--answer", qid, label)
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                entries = self.ledger().get("entries") or {}
                self.assertNotIn(qid, entries)
                self.assertEqual(self.inbound_rows(), [])
                # This question stays open for the next variant: answer it for real.
                r2, _uid, _w = self.answer_one(doc, "typed")
                self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
                # Reset inbound view for the next subTest by clearing the run ledger entry.
                led = self.ledger()
                (led.get("entries") or {}).pop(qid, None)
                path = self.run / "working" / "interview" / "intake_ledger.json"
                path.write_text(json.dumps(led), encoding="utf-8")
                rows_path = self.run / "working" / "interview" / "inbound_messages.jsonl"
                if rows_path.is_file():
                    rows_path.unlink()

    def test_row_the_helper_appends_itself_is_not_a_person_message(self):
        doc = self.next_question()
        _val, words = self.choose(doc)
        path = self.run / "working" / "interview" / "inbound_messages.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "msg_id": "fake-helper-row", "chat_id": "fake-helper-row",
            "text": words, "received_at": now_iso(),
        }) + "\n", encoding="utf-8")
        self.record.typed("hello there")
        r = self.door("--answer", doc["question_id"], words)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        entries = self.ledger().get("entries") or {}
        self.assertNotIn(doc["question_id"], entries)


if __name__ == "__main__":
    unittest.main(verbosity=2)
