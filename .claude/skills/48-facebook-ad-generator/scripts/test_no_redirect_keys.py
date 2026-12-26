#!/usr/bin/env python3
"""The keyed senders of the skills whose folder begins with a digit or a to m: a key never follows a redirect.

Each one calls a first server on 127.0.0.1 that names a second one. The first gets the key, the second must get
no call at all. No real network, no real key. Needs node, and `requests` for the Convert and Flow engine.
Run: python3 .claude/skills/48-facebook-ad-generator/scripts/test_no_redirect_keys.py
"""
import argparse
import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

SKILLS = Path(__file__).resolve().parents[2]
PAGES = SKILLS / "ghl-install-pages" / "tools"
ENGINE = SKILLS / "convert-and-flow-operator" / "tools" / "engine"
KEY = "MADE-UP-KEY-abcdef"
sys.path[:0] = [str(PAGES), str(ENGINE)]


def load(path):
    """By path: two skills have a cc_board.py and a ghl_media.py of their own."""
    spec = importlib.util.spec_from_file_location("sender_" + re.sub(r"\W", "_", path), SKILLS / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.calls.append(str(self.headers) + raw.decode("utf-8", "replace"))
        self.send_response(self.server.status)
        if self.server.target:
            self.send_header("Location", self.server.target + self.path)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    do_POST = do_PUT = do_GET

    def log_message(self, *args):
        pass


class AKeyStaysWithItsService(unittest.TestCase):
    def setUp(self):
        self.second = self.serve(200, "")
        self.first = self.serve(302, self.second.url)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.picture = self.folder / "a.png"
        self.picture.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(32))
        self.board = {"base_url": self.first.url, "token": KEY, "secret": "made-up", "timeout": 5}
        self.board_env = {"MISSION_CONTROL_URL": self.first.url, "MC_API_TOKEN": KEY}

    def serve(self, status, target):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.status, server.target, server.calls = status, target, []
        server.url = "http://127.0.0.1:%d" % server.server_port
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def refused(self, call):
        """Runs call, which must raise; closes the kept HTTPError (and its cause) so no socket warning is left."""
        with self.assertRaises(Exception) as caught:
            call()
        exc = caught.exception
        while exc is not None:
            if isinstance(exc, urllib.error.HTTPError):
                exc.close()
            exc = exc.__cause__ or exc.__context__
        return caught.exception

    def stopped(self):
        self.assertEqual(1, len(self.first.calls))
        self.assertIn(KEY, self.first.calls.pop())
        self.assertEqual([], self.second.calls, "the second address was called")

    def test_kie_balance(self):
        self.assertIn("302", str(self.refused(lambda: load("48-facebook-ad-generator/scripts/ad_build_check.py")
                                                 ._fetch_kie_balance(KEY, url=self.first.url))))
        self.stopped()

    def test_ad_board(self):
        board = load("48-facebook-ad-generator/scripts/cc_board.py")
        self.assertEqual(302, board._request("POST", self.first.url, {}, self.board)[0])
        self.stopped()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(board._current_status("run", "s0-intake", self.board))
        self.stopped()

    def test_ad_media(self):
        media = load("48-facebook-ad-generator/tools/ghl_media.py")
        with mock.patch.object(media, "GHL_SERVICES_ORIGIN", self.first.url):
            self.assertIn("HTTP 302", str(self.refused(lambda: media.upload_media(str(self.picture), "loc", "a", KEY))))
            self.stopped()
            self.assertEqual({"folderId": None, "name": "f", "http": 302, "fallback": "name-prefix"},
                             media.create_media_folder("f", "loc", KEY))
            self.stopped()
            self.assertIn("HTTP 302", str(self.refused(lambda: media.list_media("loc", KEY))))
            self.stopped()

    def test_agnes_picture(self):
        agnes = load("blackceo-signature-page/scripts/agnes_route.py")
        prompt = self.folder / "prompt.txt"
        prompt.write_text("words")
        args = argparse.Namespace(run_dir=self.folder, file="a.png", prompt_file=prompt, model="made-up", size="1x1",
                                  requested_ratio="1:1", budget_exit=0)
        import gc
        with mock.patch.object(agnes, "ENDPOINT", self.first.url), mock.patch.dict(os.environ, {agnes.KEY_VAR: KEY}), \
                contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(1, agnes.submit(args))
            gc.collect()  # submit keeps the HTTPError only as text; reap it before the check
        self.assertIn("HTTP Error 302", json.loads(said.getvalue())["error"])
        self.stopped()

    def test_notion_pages(self):
        for name in ("09-install-conversation-workflows.sh", "21-generate-client-reference-sheet.sh"):
            with self.subTest(name), mock.patch.dict(os.environ, {"NOTION_API_KEY": KEY}):
                script = (SKILLS / "conversational-ai-system" / "scripts" / name).read_text(encoding="utf-8")
                sender = {}
                exec(re.search(r"(?s)\nimport os, sys, json, re, urllib.*?(?=\ndef chunk_text)", script)[0], sender)
                sender["API"] = self.first.url
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(urllib.error.HTTPError) as caught:
                    sender["http"]("POST", "/search", {})
                self.assertEqual(302, caught.exception.code)
                caught.exception.close()
                self.stopped()

    def test_approval_record(self):
        gate = load("convert-and-flow-operator/tools/engine/cli_anything/gohighlevel/utils/safety_gate.py")
        with mock.patch.dict(os.environ, self.board_env):
            self.assertIn("HTTPError", str(self.refused(lambda: gate._fetch_record("made-up-approval"))))
        self.stopped()

    @unittest.skipUnless(importlib.util.find_spec("requests"), "the engine does not start without requests")
    def test_convert_and_flow_login_token(self):
        from cli_anything.gohighlevel.internal import endpoints, transport
        from cli_anything.gohighlevel.utils import ghl_internal_client as older
        for self.first.status in (302, 307):
            for method, body in (("GET", None), ("POST", {"a": 1})):
                with self.subTest(status=self.first.status, method=method), \
                        mock.patch.object(endpoints, "BASE_URL", self.first.url), \
                        mock.patch.object(older, "BASE_URL", self.first.url):
                    self.assertTrue(transport.InternalTransport()._do_request(method, "/x", body, KEY)["_error"])
                    self.stopped()
                    client = older.InternalGHLClient(older.TokenManager(), "loc")
                    self.assertEqual(self.first.status, client._do_request(method, "/x", body, KEY)["code"])
                    self.stopped()

    @unittest.skipUnless(importlib.util.find_spec("requests"), "the engine does not start without requests")
    def test_convert_and_flow_refresh_and_bearer_client(self):
        from cli_anything.gohighlevel.internal import transport
        from cli_anything.gohighlevel.utils import ghl_client, ghl_internal_client as older
        login_request = urllib.request.Request
        with mock.patch.object(transport, "FIREBASE_TOKEN_URL", self.first.url):
            self.assertIsNone(transport.InternalTransport()._refresh_firebase(KEY))
        self.stopped()
        with mock.patch.object(older, "FIREBASE_API_KEY", KEY), \
                mock.patch("urllib.request.Request", side_effect=lambda url, *a, **k: login_request(
                    str(url).replace("https://securetoken.googleapis.com", self.first.url), *a, **k)):
            self.assertIsNone(older.TokenManager()._refresh_firebase(KEY))
        self.stopped()
        pit = "pit-a1b2c3d4-e5f6-7890-abcd-ef1234567890"
        with mock.patch.object(ghl_client, "BASE_URL", self.first.url), \
                mock.patch.dict(os.environ, {"GOHIGHLEVEL_API_KEY": pit}):
            self.assertIn("redirect", str(self.refused(lambda: ghl_client.get("/contacts/"))))
        self.assertEqual(1, len(self.first.calls))
        self.assertIn(pit, self.first.calls.pop())
        self.assertEqual([], self.second.calls)

    def test_bulk_workflow_enroll(self):
        bulk = load("ghl-install-pages/tools/ghl_bulk_workflow_enroll.py")
        with mock.patch.object(bulk, "BASE_URL", self.first.url):
            client = bulk.GhlHttpClient(token=KEY, timeout=5)
            self.assertIn("redirect", str(self.refused(lambda: client.get_contact("c1"))))
        self.stopped()

    def test_token_liveness_exchange(self):
        script = (SKILLS / "convert-and-flow-operator" / "tools" / "check-ghl-token-liveness.sh").read_text(encoding="utf-8")
        code = re.search(r"(?s)\nimport json, os, ssl, sys, urllib.*?(?=\nPYEOF)", script)[0]
        with mock.patch("sys.argv", ["x", KEY, self.first.url]), contextlib.redirect_stdout(io.StringIO()) as said:
            exec(code, {})
        self.assertTrue(said.getvalue().startswith("INVALID"))
        self.stopped()

    def test_council_contact_lookup(self):
        council = load("council-of-wise-elders/scripts/ghl-client-emails.py")
        with mock.patch.object(council, "API", self.first.url):
            with self.assertRaises(Exception) as caught:
                council.GHL(KEY, "loc").get({"locationId": "loc", "query": "x"})
        self.assertIn("302", str(caught.exception))
        self.stopped()

    def test_ghl_seed_token_exchange(self):
        seed = load("ghl-install-pages/tools/seed-ghl-auth.py")
        with mock.patch.object(seed, "FIREBASE_TOKEN_URL", self.first.url):
            with self.assertRaises(Exception) as caught:
                seed._exchange(KEY)
        self.assertIn("HTTP 302", str(caught.exception))
        self.stopped()

    def test_page_board(self):
        board = load("ghl-install-pages/tools/cc_board.py")
        self.assertEqual(302, board._post_json(self.first.url, {}, self.board)[0])
        self.stopped()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(board.fetch_persona_bundle("task", env=self.board_env))
        self.stopped()

    def test_page_media(self):
        media = load("ghl-install-pages/tools/ghl_media.py")
        with mock.patch.object(media, "GHL_SERVICES_ORIGIN", self.first.url):
            for call in (lambda: media.upload_media(str(self.picture), "loc", "a", KEY),
                         lambda: media.create_media_folder("f", "loc", KEY)):
                self.assertIn("HTTP 302", str(self.refused(call)))
                self.stopped()

    def test_vercel(self):
        vercel = load("ghl-install-pages/tools/ghl_vercel.py")
        for method, body in (("GET", None), ("POST", {})):
            self.assertIn("HTTP 302", str(self.refused(lambda: vercel._http_request(method, self.first.url, body, token=KEY))))
            self.stopped()

    def test_voice(self):
        voice = load("motion-video-plus/scripts/tts.py")
        with mock.patch.object(voice, "API", self.first.url):
            self.assertIn("HTTP 302", str(self.refused(lambda: voice.tts_request(KEY, "made-up", "voice", 0.4, "words"))))
        self.stopped()

    def test_calls_made_inside_the_browser_page(self):
        canvas = load("ghl-install-pages/tools/ghl_rest_canvas.py")
        login = re.compile(r"(?s)fetch\(lc\.url, \{.*?\}\)")
        calls = {method: canvas.build_fetch_js(method, "/x", body, origin=self.first.url, token_global="login")
                 for method, body in (("GET", None), ("DELETE", None), ("POST", {"a": 1}), ("PUT", {"a": 1}))}
        del calls["DELETE"]  # fetch never sends DELETE differently from GET here; the server above has no DELETE
        calls["ghl_auth.py"] = login.search(load("ghl-install-pages/tools/ghl_auth.py").PLAYWRIGHT_SEED_JS)[0]
        calls["inject-ghl-auth.sh"] = login.search((PAGES / "inject-ghl-auth.sh").read_text(encoding="utf-8"))[0]
        page = ("const window = {login: %s}, lcHeaders = {'token-id': window.login}, lc = {url: %s};"
                "(%s).then(() => process.exit(0), () => process.exit(7));")
        for name, call in calls.items():
            with self.subTest(name):
                ran = subprocess.run(["node", "-e", page % (json.dumps(KEY), json.dumps(self.first.url), call)],
                                     capture_output=True, text=True, timeout=60)
                self.assertEqual(7, ran.returncode, ran.stderr)
                self.stopped()


if __name__ == "__main__":
    unittest.main()
