"""F122-A2 — after a lost connection it reads status and does not resend."""
from __future__ import annotations

import json
import unittest

from support import StandInForwarder, session_for
from studio.door import ConnectionLost, ServiceUnavailable


def attempted(forwarder):
    return [json.loads(request.body) for request in forwarder.requests]


class TestLostConnection(unittest.TestCase):
    def test_lost_start_chat_for_a_new_chat_reads_status_and_never_resends(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        forwarder.drop_next(ConnectionLost("answer lost after the write was sent"))
        result = session.route(
            "have the app build that page",
            request_key="req-lost-new",
            words="Build the landing page.",
        )
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["failure_code"], "unknown_outcome")
        self.assertEqual(result["next_supported_action"], "status")
        self.assertFalse(result["resent"])
        self.assertFalse(result["local_fallback"])
        self.assertEqual(result["request_key"], "req-lost-new")

        calls = attempted(forwarder)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["call"], "start_chat")
        self.assertEqual(calls[0]["request_key"], "req-lost-new")
        self.assertEqual(result["status_call"]["call"], "read_events")
        self.assertEqual(result["status_call"]["request_key"], calls[1]["request_key"])
        self.assertTrue(calls[1]["request_key"].startswith("status-"))
        self.assertNotEqual(calls[1]["request_key"], "req-lost-new")
        self.assertEqual(result["status"]["state"], "done")
        self.assertEqual(result["status"]["answer"]["events"][0]["event_id"], "evt-1")
        self.assertEqual(sum(1 for call in calls if call["call"] == "start_chat"), 1)

    def test_lost_start_chat_with_a_chat_in_hand_reads_that_chats_status(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        session.route("have the app build that page", request_key="req-build-1", words="Build the page.")
        forwarder.drop_next(ConnectionLost("dropped after send"))
        result = session.route("have the app build that page", request_key="req-lost-known", words="Move a section.")
        self.assertEqual(result["state"], "unknown")
        calls = attempted(forwarder)
        self.assertEqual([call["call"] for call in calls], ["start_chat", "start_chat", "read_chat"])
        self.assertEqual(calls[1]["chat_id"], "chat-1")
        self.assertEqual(result["status_call"]["call"], "read_chat")
        self.assertEqual(result["status_call"]["chat_id"], "chat-1")
        self.assertEqual(result["status"]["state"], "done")
        self.assertEqual(result["status"]["answer"]["chat"]["chat_id"], "chat-1")
        self.assertEqual(sum(1 for call in calls if call.get("request_key") == "req-lost-known"), 1)

    def test_repeating_a_lost_request_key_returns_the_first_answer_and_sends_nothing(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        forwarder.drop_next(ConnectionLost("dropped"))
        first = session.route("have the app build that page", request_key="req-lost-repeat", words="Build it.")
        self.assertEqual(first["state"], "unknown")
        count = len(forwarder.requests)
        again = session.route("have the app build that page", request_key="req-lost-repeat", words="Build it.")
        self.assertTrue(again["reused_answer"])
        self.assertEqual(again["state"], "unknown")
        self.assertEqual(len(forwarder.requests), count)
        calls = attempted(forwarder)
        self.assertEqual(sum(1 for call in calls if call["call"] == "start_chat"), 1)

    def test_lost_status_read_is_not_retried_and_the_write_is_not_resent(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        forwarder.drop_next(ConnectionLost("write dropped"))
        forwarder.drop_next(ConnectionLost("status dropped"))
        result = session.route("have the app build that page", request_key="req-lost-both", words="Build it.")
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["status"]["state"], "unavailable")
        self.assertFalse(result["status"]["resent"])
        calls = attempted(forwarder)
        self.assertEqual(len(calls), 2)
        self.assertEqual([call["call"] for call in calls], ["start_chat", "read_events"])
        self.assertEqual(sum(1 for call in calls if call["call"] == "start_chat"), 1)

    def test_status_read_can_be_asked_again_later_without_resending_the_write(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        forwarder.drop_next(ConnectionLost("write dropped"))
        session.route("have the app build that page", request_key="req-lost-later", words="Build it.")
        before = len(forwarder.requests)
        status = session.read_status(request_key="req-status-later", run_id="run-a")
        self.assertEqual(status["state"], "done")
        self.assertEqual(len(forwarder.requests), before + 1)
        calls = attempted(forwarder)
        self.assertEqual(calls[-1]["call"], "read_events")
        self.assertEqual(calls[-1]["request_key"], "req-status-later")
        self.assertEqual(sum(1 for call in calls if call["call"] == "start_chat"), 1)

    def test_lost_read_is_not_resent(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        forwarder.drop_next(ConnectionLost("read dropped"))
        status = session.read_status(request_key="req-read-lost", run_id="run-a")
        self.assertEqual(status["state"], "unavailable")
        self.assertEqual(len(forwarder.requests), 1)
        self.assertEqual(attempted(forwarder)[0]["call"], "read_events")

    def test_unreachable_before_send_fails_without_local_work_and_the_same_request_can_follow(self):
        forwarder = StandInForwarder()
        session = session_for(forwarder)
        forwarder.drop_next(ServiceUnavailable("could not connect"))
        failed = session.route("have the app build that page", request_key="req-retry-1", words="Build it.")
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["failure_code"], "unavailable")
        self.assertEqual(failed["retry"], "same_request")
        self.assertFalse(failed["local_fallback"])
        self.assertEqual(len(forwarder.requests), 1)
        self.assertNotIn("status_call", failed)
        ok = session.route("have the app build that page", request_key="req-retry-1", words="Build it.")
        self.assertEqual(ok["state"], "done")
        calls = attempted(forwarder)
        self.assertEqual(sum(1 for call in calls if call["call"] == "start_chat"), 2)
        self.assertEqual(len(forwarder.called("start_chat")), 1)
        self.assertEqual(forwarder.called("start_chat")[0]["request_key"], "req-retry-1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
