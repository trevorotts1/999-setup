"""F122-A2 and F122-A4 — the real transport against a real server on this machine."""
from __future__ import annotations

import json
import socket
import struct
import threading
import unittest

from support import APP_OFF_SENTENCE, TOKEN_ENV, URL_ENV, StudioSession
from studio.door import REDIRECT_SENTENCE

TOKEN = "TEST-ONLY-BOX-TOKEN-NOT-A-SECRET"
STATUS_OK = {"ok": True, "call": "read_events", "events": [], "next_after": None}


def answer(status, payload):
    body = json.dumps(payload).encode()
    return b"HTTP/1.1 %d X\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % (status, len(body)) + body


RESET = object()


class LoopbackCommandCenter:
    """Reads each whole request, then gives the next listed answer: raw bytes, or a reset."""

    def __init__(self, *answers):
        self.answers = answers
        self.calls = []
        self.heads = []
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(20)
        self.url = "http://127.0.0.1:%d" % self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.listener.close()
        self.thread.join(5)

    def _serve(self):
        for reply in self.answers:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            with conn, conn.makefile("rb") as stream:
                length, head = 0, b""
                for line in iter(stream.readline, b"\r\n"):
                    head += line
                    if line.lower().startswith(b"content-length:"):
                        length = int(line.split(b":")[1])
                self.heads.append(head)
                self.calls.append(json.loads(stream.read(length) or b"null"))
                if reply is RESET:
                    conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                else:
                    conn.sendall(reply)


def session_at(url):
    return StudioSession(environ={URL_ENV: url, TOKEN_ENV: TOKEN})


def build(url):
    return session_at(url).route("have the app build that page", request_key="req-real-1", words="Build it.")


class TestRealTransport(unittest.TestCase):
    def test_a2_every_failure_after_the_call_was_sent_reads_status_and_never_resends(self):
        whole = answer(200, {"ok": True, "chat_id": "chat-1"})
        failures = {
            "reset": RESET,
            "closed": b"",
            "answer cut off": whole[:-5],
            "refusal cut off": answer(500, {"ok": False, "refusal": "door_unavailable"})[:-5],
            "gateway page": b"HTTP/1.1 502 X\r\nContent-Length: 3\r\n\r\nbad",
            "app unreachable": answer(503, {"ok": False, "refusal": "app_unreachable", "message": "x"}),
            "app answer lost": answer(502, {"ok": False, "refusal": "door_unavailable", "message": "x"}),
        }
        for name, reply in failures.items():
            with self.subTest(name), LoopbackCommandCenter(reply, answer(200, STATUS_OK)) as server:
                result = build(server.url)
                self.assertEqual(result["state"], "unknown")
                self.assertEqual(result["status"]["state"], "done")
                self.assertEqual([call["call"] for call in server.calls], ["start_chat", "read_events"])

    def test_a2_a_refused_connection_still_says_nothing_was_sent(self):
        with LoopbackCommandCenter() as server:
            url = server.url
        result = build(url)
        self.assertEqual((result["state"], result["retry"]), ("failed", "same_request"))
        self.assertNotIn("status", result)

    def test_a4_a_box_the_app_does_not_know_or_an_app_that_is_off_gives_the_phase_one_sentence(self):
        for refusal in ("door_box_not_paired", "app_not_on"):
            with self.subTest(refusal), LoopbackCommandCenter(answer(403, {"ok": False, "refusal": refusal})) as server:
                result = build(server.url)
                self.assertEqual((result["state"], result.get("sentence")), ("app_off", APP_OFF_SENTENCE))
                self.assertEqual(len(server.calls), 1)

    def test_a_redirect_is_refused_and_the_second_address_never_gets_the_token(self):
        def read(url):
            return session_at(url).read_status(request_key="req-real-2")

        with LoopbackCommandCenter(*[answer(200, STATUS_OK)] * 10) as second:
            for status in (301, 302, 303, 307, 308):
                moved = b"HTTP/1.1 %d X\r\nLocation: %s/\r\nContent-Length: 0\r\n\r\n" % (status, second.url.encode())
                for ask in (build, read):
                    with self.subTest(status=status, ask=ask.__name__), LoopbackCommandCenter(moved) as first:
                        result = ask(first.url)
                        self.assertIn(TOKEN.encode(), first.heads[0])
                        self.assertEqual((result["state"], result["failure_code"]), ("refused", "redirect_refused"))
                        self.assertEqual(result["message"], REDIRECT_SENTENCE)
                        self.assertNotIn(TOKEN, json.dumps(result))
            self.assertEqual(second.heads, [], "the second address was called, with the token if it is listed here")


if __name__ == "__main__":
    unittest.main(verbosity=2)
