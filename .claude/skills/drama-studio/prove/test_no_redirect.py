"""A redirect never carries the Drama Studio key, pairing code or enrollment secret onward.

Two made-up servers on 127.0.0.1: the first answers every call with a redirect to the
second, and the second must receive nothing. No real network, no real key.
"""
import contextlib
import http.server
import importlib.util
import io
import os
import pathlib
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SKILL = pathlib.Path(__file__).resolve().parents[1]
REPO = SKILL.parents[2]
KEY = "TEST-ONLY-KEY-NOT-A-SECRET"
SECRET = "TEST-ONLY-ENROLL-NOT-A-SECRET"
CODE = "ABCD-2345"
# The other two copies exist in the repository only, not beside an installed skill.
BRIDGES = [p for p in (SKILL / "studio_bridge.py", REPO / "shared-bridge" / "studio_bridge.py",
                       SKILL.parent / "drama-song-ad-factory" / "shared-bridge" / "studio_bridge.py")
           if p.is_file()]


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0)).decode()
        self.server.calls.append("%s %s\n%s\n%s" % (self.command, self.path, self.headers, body))
        out = b'{"ok": true}'
        self.send_response(self.server.status)
        if self.server.status != 200:
            self.send_header("Location", self.server.target + self.path)
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST

    def log_message(self, *args):
        pass


class NoRedirectTests(unittest.TestCase):
    def serve(self, status=200, target=""):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.status, server.target, server.calls = status, target, []
        server.url = "http://127.0.0.1:%d" % server.server_address[1]
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (pathlib.Path(tmp.name) / "machine.key").write_text(KEY + "\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DRAMA_STUDIO_", "DS_"))}
        env.update(DRAMA_STUDIO_STATE=tmp.name, DS_ENROLLMENT_SECRET=SECRET)
        patcher = patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        sys.path.insert(0, str(SKILL))          # studio_bridge imports its sibling studio_claim
        self.addCleanup(sys.path.remove, str(SKILL))

    def refused(self, call, private, sentence):
        """`call(url)` returns what the owner is shown; it must be the sentence."""
        second = self.serve()
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                first = self.serve(status, second.url)
                second.calls.clear()
                try:
                    shown = call(first.url)
                finally:
                    self.assertEqual("".join(second.calls), "", "the second address was called")
                self.assertEqual(len(first.calls), 1)
                self.assertIn(private, first.calls[0])       # the call really carried it
                self.assertIn(sentence, shown)
                self.assertNotIn(private, shown)

    def command(self, module, *argv):
        def call(url):
            err = io.StringIO()
            with patch.dict(os.environ, DRAMA_STUDIO_URL=url), contextlib.redirect_stderr(err):
                self.assertEqual(module.main(list(argv)), 2)
            return err.getvalue()
        return call

    def test_every_copy_of_the_bridge(self):
        for index, path in enumerate(BRIDGES):
            bridge = load(path, "no_redirect_bridge_%d" % index)
            for method, body in (("POST", {"orders": True}), ("GET", None)):
                with self.subTest(copy=str(path), method=method):
                    def call(url):
                        status, out = bridge._http(method, url + "/api/studio/checkin", key=KEY, body=body)
                        self.assertEqual((status // 100, out["code"]), (3, "REDIRECT_REFUSED"))
                        return out["message"]
                    self.refused(call, KEY, getattr(bridge, "REDIRECT_SENTENCE", "?"))

    def test_an_upload_tells_the_owner_why(self):
        photo = pathlib.Path(os.environ["DRAMA_STUDIO_STATE"]) / "photo.png"
        photo.write_bytes(b"\x89PNG" + b"\0" * 16)
        bridge = load(BRIDGES[0], "no_redirect_upload")

        def call(url):
            (photo.parent / "machine.url").write_text(url)
            with self.assertRaises(bridge.LedgerError) as caught:
                bridge.upload_file(photo)
            self.assertEqual(caught.exception.code, "REDIRECT_REFUSED")
            return str(caught.exception)
        self.refused(call, KEY, getattr(bridge, "REDIRECT_SENTENCE", "?"))

    def test_pair_enroll_link_and_check_in(self):
        studio = load(SKILL / "studio.py", "no_redirect_studio")
        check = load(SKILL / "studio_check.py", "no_redirect_check")
        for module, private, argv in ((studio, CODE, ("pair", CODE)), (studio, SECRET, ("pair",)),
                                      (studio, KEY, ("link", "--print")), (check, KEY, ("--order",))):
            with self.subTest(command=argv):
                self.refused(self.command(module, *argv), private, getattr(module, "REDIRECT_SENTENCE", "?"))


if __name__ == "__main__":
    unittest.main()
