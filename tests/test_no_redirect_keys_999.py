#!/usr/bin/env python3
"""The 999-only senders never carry a key or a signed assertion to a redirect target.

Two made-up servers on 127.0.0.1: the first answers with a redirect to the second, the
second writes down what it gets. No real network, no real key.

Run: python3 -I -B tests/test_no_redirect_keys_999.py
"""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import sys
import tempfile
import threading
import types
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAIL = ROOT / "tools" / "boss-heartbeat-mail.py"
TOKEN = "MADE-UP-TOKEN-abcdef"
CODES = (301, 302, 303, 307, 308)


class Handler(BaseHTTPRequestHandler):
    def _serve(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.calls.append((self.command, self.path, dict(self.headers), body))
        status, out, target = self.server.routes.get(self.path, (200, b"{}", None))
        self.send_response(status)
        if target:
            self.send_header("Location", target)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _serve

    def log_message(self, *args):
        pass


class MailKeepsItsKey(unittest.TestCase):
    def serve(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.routes, server.calls = {}, []
        server.url = "http://127.0.0.1:%d" % server.server_port
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def setUp(self):
        self.first = self.serve()
        self.second = self.serve()

    def run_mail(self, token_route, send_route):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        key_file = pathlib.Path(folder.name) / "sa.json"
        key_file.write_text(json.dumps({"client_email": "made-up@example.test",
                                        "private_key": "MADE-UP-PEM"}))
        self.first.routes = {"/token": token_route, "/send": send_route}
        spec = importlib.util.spec_from_file_location("boss_heartbeat_mail", MAIL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.TOKEN_URL = self.first.url + "/token"
        real_request = urllib.request.Request

        def local_request(url, *args, **kwargs):
            # the Gmail address is a module literal; point it at the made-up server
            if isinstance(url, str) and url.startswith("https://gmail.googleapis.com/"):
                url = self.first.url + "/send"
            return real_request(url, *args, **kwargs)

        argv = ["boss-heartbeat-mail.py", "--from", "sender@example.test",
                "--to", "to@example.test", "--subject", "made-up"]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"GOOGLE_SA_KEY_FILE": str(key_file)}), \
                mock.patch.object(mod.subprocess, "run", return_value=types.SimpleNamespace(
                    returncode=0, stdout=b"made-up-signature")), \
                mock.patch.object(urllib.request, "Request", local_request), \
                mock.patch.object(sys, "argv", argv), \
                mock.patch.object(sys, "stdin", io.StringIO("body")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = mod.main()
        return rc, out.getvalue(), err.getvalue()

    def test_a_call_without_a_redirect_is_as_before(self):
        rc, out, err = self.run_mail((200, b'{"access_token": "%s"}' % TOKEN.encode(), None),
                                     (200, b"{}", None))
        self.assertEqual(rc, 0, err)
        self.assertIn("mail: sent subject 'made-up' to to@example.test", out)
        self.assertIn(TOKEN, str(self.first.calls[1][2].get("Authorization")))
        self.assertIn(b"assertion=", self.first.calls[0][3])
        self.assertEqual(self.second.calls, [])

    def test_the_send_never_follows_a_redirect(self):
        for status in CODES:
            with self.subTest(status=status):
                self.first.calls.clear()
                self.second.calls.clear()
                rc, out, err = self.run_mail(
                    (200, b'{"access_token": "%s"}' % TOKEN.encode(), None),
                    (status, b"{}", self.second.url + "/stolen"))
                self.assertEqual(rc, 1, (out, err))
                self.assertIn("send failed", err)
                self.assertNotIn(TOKEN, err)
                self.assertEqual(self.first.calls[1][2].get("Authorization"), "Bearer " + TOKEN)
                self.assertEqual(self.second.calls, [])

    def test_the_token_request_never_follows_a_redirect(self):
        for status in CODES:
            with self.subTest(status=status):
                self.first.calls.clear()
                self.second.calls.clear()
                rc, out, err = self.run_mail(
                    (status, b'{"access_token": "%s"}' % TOKEN.encode(), self.second.url + "/stolen"),
                    (200, b"{}", None))
                self.assertEqual(rc, 1, (out, err))
                self.assertIn("token request failed", err)
                self.assertEqual(self.second.calls, [])


if __name__ == "__main__":
    unittest.main()
