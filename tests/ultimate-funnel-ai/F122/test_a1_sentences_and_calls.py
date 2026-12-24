"""F122-A1 — each mapped sentence leads to exactly one call with the original request key."""
from __future__ import annotations

import json
import unittest

from support import SKILL_PARENT, StudioRefusal, StudioSession, StandInForwarder, session_for
from standin_forwarder import DEFAULT_LINK
from studio.door import SENTENCE_CALLS


def bodies(forwarder):
    return [json.loads(request.body) for request in forwarder.requests]


class TestMappedSentences(unittest.TestCase):
    def test_the_skill_file_claude_loads_names_every_mapped_sentence_and_the_studio_instructions(self):
        _, front, body = (SKILL_PARENT / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)
        description = " ".join(front.split("description: >")[1].split("metadata:")[0].split())
        self.assertLessEqual(len(description), 1024)
        for sentence in SENTENCE_CALLS:
            self.assertIn(sentence, description)
            self.assertIn(sentence, body)
        self.assertIn("studio/README.md", body)
        self.assertTrue((SKILL_PARENT / "studio" / "README.md").is_file())

    def test_open_my_funnel_app_is_one_owner_link_call_with_the_original_key(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        result = session.route("open my funnel app", request_key="Req_Open:1")
        self.assertEqual(result["state"], "done")
        self.assertEqual(result["request_key"], "Req_Open:1")
        self.assertEqual(result["link"], DEFAULT_LINK)
        self.assertIsNone(result["notice"])
        self.assertTrue(result["keeper_running"])
        self.assertEqual(len(forwarder.requests), 1)
        self.assertEqual(bodies(forwarder), [{
            "version": 1, "call": "owner_link", "request_key": "Req_Open:1", "door": "claude-nine",
        }])
        request = forwarder.requests[0]
        self.assertEqual(request.method, "POST")
        self.assertTrue(request.url.endswith("/api/funnel-studio/door"))
        self.assertEqual(request.headers["Authorization"], "Bearer " + forwarder.token)
        self.assertNotIn(forwarder.token, json.dumps(result))

    def test_let_me_drive_is_one_owner_link_call(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        result = session.route("  Let me drive!  ", request_key="req-drive-1")
        self.assertEqual(result["state"], "done")
        self.assertEqual(result["link"], DEFAULT_LINK)
        self.assertEqual(len(forwarder.requests), 1)
        self.assertEqual(bodies(forwarder)[0]["call"], "owner_link")
        self.assertEqual(bodies(forwarder)[0]["request_key"], "req-drive-1")

    def test_have_the_app_build_that_page_is_one_start_chat_call_then_read_chat(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        built = session.route(
            "have the app build that page",
            request_key="req-build-1",
            words="Build the landing page for the evening class.",
            page_ref="page-1",
        )
        self.assertEqual(built["state"], "done")
        self.assertEqual(built["chat_id"], "chat-1")
        self.assertEqual(len(forwarder.requests), 1)
        self.assertEqual(bodies(forwarder)[0], {
            "version": 1,
            "call": "start_chat",
            "request_key": "req-build-1",
            "door": "claude-nine",
            "chat_id": None,
            "words": "Build the landing page for the evening class.",
            "page_ref": "page-1",
        })
        self.assertEqual(forwarder.called("start_chat")[0]["words"], "Build the landing page for the evening class.")

        finished = session.route("what did the app finish?", request_key="req-finish-1")
        self.assertEqual(finished["state"], "done")
        self.assertEqual(len(forwarder.requests), 2)
        self.assertEqual(bodies(forwarder)[1], {
            "version": 1,
            "call": "read_chat",
            "request_key": "req-finish-1",
            "door": "claude-nine",
            "chat_id": "chat-1",
        })
        self.assertEqual(finished["answer"]["latest_agent_words"], "Done in 4 steps. The draft page is ready.")
        self.assertEqual(len(forwarder.called("start_chat")), 1)
        self.assertEqual(len(forwarder.called("read_chat")), 1)

    def test_what_did_the_app_finish_with_no_chat_reads_events_in_one_call(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        result = session.route("what did the app finish?", request_key="req-finish-2", run_id="run-a")
        self.assertEqual(result["state"], "done")
        self.assertEqual(len(forwarder.requests), 1)
        self.assertEqual(bodies(forwarder), [{
            "version": 1,
            "call": "read_events",
            "request_key": "req-finish-2",
            "door": "claude-nine",
            "after": None,
            "run_id": "run-a",
        }])
        self.assertEqual(result["answer"]["events"][0]["event_id"], "evt-1")

    def test_continuing_a_chat_carries_the_chat_id(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        session.route("have the app build that page", request_key="req-1", words="Build the page.")
        second = session.route("have the app build that page", request_key="req-2", words="Change the headline.")
        self.assertEqual(second["state"], "done")
        self.assertEqual(bodies(forwarder)[1]["chat_id"], "chat-1")
        self.assertEqual(len(forwarder.requests), 2)

    def test_repeated_request_key_returns_first_answer_and_sends_nothing_twice(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        first = session.route("open my funnel app", request_key="req-same-1")
        again = session.route("open my funnel app", request_key="req-same-1")
        self.assertEqual(again["link"], first["link"])
        self.assertTrue(again["reused_answer"])
        self.assertEqual(len(forwarder.requests), 1)
        with self.assertRaises(StudioRefusal) as caught:
            session.route("what did the app finish?", request_key="req-same-1")
        self.assertEqual(caught.exception.code, "request_key_reused")
        self.assertEqual(len(forwarder.requests), 1)

    def test_unmapped_sentence_and_bad_keys_are_refused_before_any_call(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        with self.assertRaises(StudioRefusal) as caught:
            session.route("delete everything", request_key="req-x")
        self.assertEqual(caught.exception.code, "unmapped_sentence")
        for bad in ("", "bad key", "bad/key", "-leading", "x" * 140):
            with self.assertRaises(StudioRefusal) as caught:
                session.route("open my funnel app", request_key=bad)
            self.assertEqual(caught.exception.code, "invalid_input")
        with self.assertRaises(StudioRefusal):
            session.route("have the app build that page", request_key="req-y", page_ref="bad page")
        with self.assertRaises(StudioRefusal):
            session.route("have the app build that page", request_key="req-z", words="   ")
        self.assertEqual(forwarder.requests, [])

    def test_keeper_stopped_notice_is_relayed(self):
        forwarder = StandInForwarder(keeper_running=False)
        session = session_for(forwarder)
        result = session.route("open my funnel app", request_key="req-keeper-1")
        self.assertFalse(result["keeper_running"])
        self.assertIn("keeper is stopped", result["notice"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
