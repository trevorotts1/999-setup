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

    def tool_output(self, text):
        """A Bash tool result row: not a person message; proves a question was printed."""
        self.append({
            "type": "user", "isSidechain": False,
            "uuid": new_uuid(), "timestamp": now_iso(), "sessionId": self.sid,
            "message": {"role": "user", "content": [{
                "type": "tool_result", "tool_use_id": new_uuid(), "content": text,
            }]},
        })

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

    def test_signature_answer_of_word_colon_lines_counts_whole(self):
        r = self.door("--signature", "--sig-next")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.record.tool_output(r.stdout)
        self.record.typed("QUICK")
        r = self.door("--signature", "--sig-answer", "sp_mode", "QUICK")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.record.tool_output(r.stdout)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["question_id"], "q1")
        whole = "Title: My Big Talk\nPromise: Calm in 30 days"
        uid = self.record.typed(whole)
        r = self.door("--signature", "--sig-answer", "q1", whole)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        entry = (self.ledger().get("sp_entries") or {})["q1"]
        self.assertEqual(entry.get("value"), whole)
        self.assertEqual(entry.get("owner_msg_id"), uid)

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


    # --- second round: the record alone proves, whole answers only ----------
    def walk_to(self, target_qid):
        for _ in range(60):
            doc = self.next_question()
            if doc.get("question_id") == target_qid:
                return doc
            self.assertTrue(doc.get("question_id"), doc)
            r, _uid, _w = self.answer_one(doc, "typed")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.fail(f"question {target_qid} never came")

    def pick_multi(self, pairs, ts=None):
        uid, auid, tuid = new_uuid(), new_uuid(), new_uuid()
        ts = ts or now_iso()
        questions = [{"question": q, "header": "Your deck", "multiSelect": False,
                      "options": [{"label": a, "description": "A choice"}]}
                     for q, a in pairs]
        self.record.append({
            "type": "assistant", "isSidechain": False,
            "uuid": auid, "timestamp": ts, "sessionId": self.record.sid,
            "message": {"role": "assistant", "content": [{
                "type": "tool_use", "id": tuid, "name": "AskUserQuestion",
                "input": {"questions": questions}}]},
        })
        self.record.append({
            "type": "user", "isSidechain": False,
            "uuid": uid, "timestamp": ts, "sessionId": self.record.sid,
            "sourceToolAssistantUUID": auid,
            "toolUseResult": {"questions": questions,
                              "answers": {q: a for q, a in pairs},
                              "annotations": {}},
            "message": {"role": "user", "content": [{
                "type": "tool_result", "tool_use_id": tuid,
                "content": "\n".join(a for _q, a in pairs)}]},
        })
        return uid

    def test_i_do_not_want_a_voice_recording_does_not_prove_voice(self):
        doc = self.walk_to("deliverables")
        uid = self.record.typed("I do not want a voice recording")
        r = self.door("--answer", "deliverables", "voice")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("deliverables", self.ledger().get("entries") or {})
        self.assertNotIn(uid, [row["msg_id"] for row in self.inbound_rows()])

    def test_yesterday_does_not_prove_yes(self):
        doc = self.walk_to("pick_for_me")
        self.assertEqual(doc["question_id"], "pick_for_me")
        uid = self.record.typed("yesterday")
        r = self.door("--answer", "pick_for_me", "yes")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("pick_for_me", self.ledger().get("entries") or {})
        self.assertNotIn(uid, [row["msg_id"] for row in self.inbound_rows()])

    def test_pick_from_a_box_that_asked_something_else_does_not_count(self):
        doc = self.next_question()
        _val, words = self.choose(doc)
        self.record.pick("Shall I install the tool?", words)
        r = self.door("--answer", doc["question_id"], words)
        self.assert_refused_nothing_saved(doc, r)

    def test_box_with_two_interview_questions_counts_each_for_its_own(self):
        doc = self.next_question()
        _val, word1 = self.choose(doc)
        word2 = "Grow a calm business"
        uid = self.pick_multi([(doc["prompt"], word1),
                               ("What is it about? Tell me like you would tell a friend.", word2)])
        r1 = self.door("--answer", doc["question_id"], word1)
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        doc2 = self.next_question()
        self.assertEqual(doc2["question_id"], "topic")
        r2 = self.door("--answer", "topic", word2)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        entries = self.ledger().get("entries") or {}
        self.assertEqual(entries["presentation_type"]["value"], "from_scratch")
        self.assertEqual(entries["topic"]["value"], "Grow a calm business")
        rows = self.inbound_rows()
        self.assertEqual([row["msg_id"] for row in rows], [uid])
        self.assertEqual(rows[0].get("record_text"), f"{word1}\n{word2}")
        self.assertEqual(rows[0]["text"], "from_scratch Grow a calm business")

    def test_three_plain_lines_do_not_count_as_three_answers(self):
        doc = self.next_question()
        _val, word1 = self.choose(doc)
        word2, word3 = "Grow a calm business", "Solo founders"
        uid = self.record.typed(f"{word1}\n{word2}\n{word3}")
        for qid, words in ((doc["question_id"], word1), ("topic", word2),
                           ("audience", word3)):
            r = self.door("--answer", qid, words)
            self.assertNotEqual(r.returncode, 0, (qid, r.stdout + r.stderr))
            self.assertNotIn(qid, self.ledger().get("entries") or {})
        self.assertNotIn(uid, [row["msg_id"] for row in self.inbound_rows()])

    def test_named_lines_count_each_for_its_own_question(self):
        doc = self.next_question()
        _val, word1 = self.choose(doc)
        word2, word3 = "Grow a calm business", "Solo founders"
        whole = (f"presentation_type: {word1}\ntopic: {word2}\n"
                 f"audience: {word3}")
        uid = self.record.typed(whole)
        # The whole named message counts for no single question whole.
        r_bad = self.door("--answer", "topic", whole)
        self.assertNotEqual(r_bad.returncode, 0, r_bad.stdout + r_bad.stderr)
        r1 = self.door("--answer", doc["question_id"], word1)
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        doc2 = self.next_question()
        self.assertEqual(doc2["question_id"], "topic")
        r2 = self.door("--answer", "topic", word2)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        doc3 = self.next_question()
        self.assertEqual(doc3["question_id"], "audience")
        r3 = self.door("--answer", "audience", word3)
        self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
        entries = self.ledger().get("entries") or {}
        self.assertEqual(entries["presentation_type"]["value"], "from_scratch")
        self.assertEqual(entries["topic"]["value"], "Grow a calm business")
        self.assertEqual(entries["audience"]["value"], "Solo founders")
        rows = self.inbound_rows()
        self.assertEqual([row["msg_id"] for row in rows], [uid])
        self.assertEqual(rows[0].get("record_text"), whole)
        self.assertEqual(rows[0]["text"], "from_scratch Grow a calm business Solo founders")

    # --- third round: a typed message counts whole, or in named parts only --
    def test_two_paragraph_answer_passes_whole(self):
        doc = self.walk_to("topic")
        whole = "Grow a calm business.\n\nIt helps tired founders sleep."
        uid = self.record.typed(whole)
        r = self.door("--answer", "topic", whole)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        entries = self.ledger().get("entries") or {}
        self.assertEqual(entries["topic"]["value"], whole)
        rows = [row for row in self.inbound_rows() if row["msg_id"] == uid]
        self.assertEqual([row["text"] for row in rows], [whole])
        self.assertEqual([row.get("record_text") for row in rows], [whole])
        # And the interview with this answer in it finishes.
        for _ in range(90):
            nxt = self.next_question()
            if nxt.get("status") == "complete":
                break
            r2, _uid2, _w2 = self.answer_one(nxt, "typed")
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        else:
            self.fail("interview did not end within 90 questions")
        done = self.door("--complete")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_first_line_alone_does_not_prove_a_two_paragraph_answer(self):
        doc = self.walk_to("topic")
        uid = self.record.typed("Grow a calm business.\n\nIt helps tired founders.")
        r = self.door("--answer", "topic", "Grow a calm business.")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("topic", self.ledger().get("entries") or {})
        self.assertNotIn(uid, [row["msg_id"] for row in self.inbound_rows()])

    def test_second_paragraph_does_not_answer_the_next_question(self):
        doc = self.walk_to("topic")
        whole = "Grow a calm business.\n\nSolo founders who are tired"
        uid = self.record.typed(whole)
        r = self.door("--answer", "topic", whole)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        doc2 = self.next_question()
        self.assertEqual(doc2["question_id"], "audience")
        r2 = self.door("--answer", "audience", "Solo founders who are tired")
        self.assertNotEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertNotIn("audience", self.ledger().get("entries") or {})

    def test_leading_number_and_dash_in_free_text_stays(self):
        doc = self.walk_to("topic")
        uid = self.record.typed("10 - 20 people will come")
        r = self.door("--answer", "topic", "10 - 20 people will come")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        entries = self.ledger().get("entries") or {}
        self.assertEqual(entries["topic"]["value"], "10 - 20 people will come")
        rows = [row for row in self.inbound_rows() if row["msg_id"] == uid]
        self.assertEqual([row["text"] for row in rows], ["10 - 20 people will come"])

    def test_multi_choices_one_per_line_count_as_the_list(self):
        doc = self.walk_to("deliverables")
        uid = self.record.typed("Workbook\nInfographic")
        r = self.door("--answer", "deliverables", "Workbook\nInfographic")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        entries = self.ledger().get("entries") or {}
        self.assertEqual(entries["deliverables"]["value"], "workbook, infographic")
        rows = [row for row in self.inbound_rows() if row["msg_id"] == uid]
        self.assertEqual([row["text"] for row in rows], ["workbook, infographic"])

    def test_sentence_with_two_choices_does_not_prove_either(self):
        doc = self.next_question()
        _val, words = self.choose(doc)
        self.record.typed("I need A brand-new talk and My Signature talk (100+ slides)")
        r = self.door("--answer", doc["question_id"], words)
        self.assert_refused_nothing_saved(doc, r)

    def test_message_with_no_asked_at_is_refused(self):
        doc = self.next_question()
        led = self.ledger()
        (led.get("asked_at") or {}).pop(doc["question_id"], None)
        path = self.run / "working" / "interview" / "intake_ledger.json"
        path.write_text(json.dumps(led), encoding="utf-8")
        _val, words = self.choose(doc)
        self.record.typed(words)
        r = self.door("--answer", doc["question_id"], words)
        self.assert_refused_nothing_saved(doc, r)
        self.assertIn("was asked", r.stderr)

    def test_helper_may_not_shorten_a_free_text_answer(self):
        doc = self.walk_to("topic")
        uid = self.record.typed("Grow a calm business slowly")
        r = self.door("--answer", "topic", "Grow a calm business")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("topic", self.ledger().get("entries") or {})
        self.assertNotIn(uid, [row["msg_id"] for row in self.inbound_rows()])

    def test_row_keeps_record_text_word_for_word(self):
        doc = self.next_question()
        r, uid, words = self.answer_one(doc, "typed")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rows = self.inbound_rows()
        self.assertEqual([row["msg_id"] for row in rows], [uid])
        self.assertEqual(rows[0].get("record_text"), words)
        self.assertEqual(rows[0]["text"], "from_scratch")

    def test_numbered_answer_line_counts(self):
        doc = self.next_question()
        _val, words = self.choose(doc)
        uid = self.record.typed(f"1. {words}")
        r = self.door("--answer", doc["question_id"], words)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rows = self.inbound_rows()
        self.assertEqual([row["msg_id"] for row in rows], [uid])
        self.assertEqual(rows[0].get("record_text"), f"1. {words}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
