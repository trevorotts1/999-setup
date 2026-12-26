#!/usr/bin/env python3
"""shared-utils/safe_http.py: a key never reaches the address a redirect names; a download does arrive.

The opener is onboarding's own shared-utils/safe_http.py, byte for byte: change it there, then copy it here.

Two local servers stand in for the service and for the second address. Made-up keys only, no network.
Run: python3 -I tests/test_safe_http.py
"""
import importlib.util
import io
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("safe_http", os.path.join(ROOT, "shared-utils", "safe_http.py"))
safe_http = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(safe_http)

KEY = "made-up-key-123"
KEYED = {"Authorization": "Bearer " + KEY, "token-id": KEY, "x-api-key": KEY, "Cookie": "s=" + KEY,
         "User-Agent": "the-caller/1", "Accept": "image/png"}
HOST = "files.example.test"


class Site(BaseHTTPRequestHandler):
    """Records every request, then answers with the server's `answer(handler)`."""

    def log_message(self, *args):
        pass

    def reply(self, code, body=b"", **headers):
        self.send_response(code)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _any(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.got.append((self.command, self.path, self.headers, body))
        self.server.answer(self)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _any


class SafeHttp(unittest.TestCase):
    def site(self, answer, tls=None):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        server.got, server.answer = [], answer
        if tls:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        server.url = "http://127.0.0.1:%d" % server.server_address[1]
        return server

    def setUp(self):
        self.second = self.site(lambda h: h.reply(200, b"second"))

    def first(self, code, to):
        return self.site(lambda h: h.reply(code, b"<html>moved</html>", Location=to))

    def refused(self, call, request):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            call(request, timeout=5)
        self.addCleanup(caught.exception.close)
        self.assertEqual([], self.second.got, "the second address was called")
        return caught.exception

    def test_control_plain_urlopen_hands_the_key_to_the_second_address(self):
        first = self.first(302, self.second.url + "/x")
        urllib.request.urlopen(urllib.request.Request(first.url, headers=KEYED), timeout=5).close()
        self.assertEqual(KEY, self.second.got[0][2]["Token-id"])
        self.assertEqual("Bearer " + KEY, self.second.got[0][2]["Authorization"])

    def test_a_redirect_is_refused_with_a_plain_error(self):
        for code in (301, 302, 303, 307, 308):
            for method, data in (("GET", None), ("POST", KEY.encode()), ("PUT", KEY.encode())):
                with self.subTest(code=code, method=method):
                    first = self.first(code, self.second.url + "/x")
                    error = self.refused(safe_http.open_keyed, urllib.request.Request(
                        first.url + "/?key=" + KEY, data=data, headers=KEYED, method=method))
                    self.assertEqual(code, error.code)
                    self.assertIn(safe_http.REFUSED, str(error))
                    self.assertNotIn(KEY, str(error))

    def test_a_redirect_to_the_same_host_is_refused_too(self):
        site = self.site(lambda h: h.reply(302, Location="/other"))
        self.refused(safe_http.open_keyed, urllib.request.Request(site.url, headers=KEYED))
        self.assertEqual(1, len(site.got))

    def test_method_body_headers_and_answer_stay_the_caller_s(self):
        site = self.site(lambda h: h.reply(201, b"made", **{"X-Told": "yes"}))
        with safe_http.open_keyed(urllib.request.Request(
                site.url + "/a?b=1", data=b"body", headers=KEYED, method="PATCH"), timeout=5) as resp:
            self.assertEqual((201, "yes", b"made"), (resp.status, resp.headers["X-Told"], resp.read()))
        method, path, headers, body = site.got[0]
        self.assertEqual(("PATCH", "/a?b=1", b"body", KEY), (method, path, body, headers["Token-id"]))

    def test_errors_and_the_time_limit_stay_the_caller_s(self):
        site = self.site(lambda h: h.reply(404, b"no such thing"))
        with self.assertRaises(urllib.error.HTTPError) as caught:
            safe_http.open_keyed(site.url, timeout=5)
        self.addCleanup(caught.exception.close)
        self.assertEqual((404, b"no such thing"), (caught.exception.code, caught.exception.read()))
        slow = self.site(lambda h: time.sleep(2))
        began = time.monotonic()
        with self.assertRaises(OSError):
            safe_http.open_keyed(slow.url, timeout=0.3)
        self.assertLess(time.monotonic() - began, 1.8)

    def test_a_download_arrives_from_the_second_address_without_the_key(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cert, key = os.path.join(tmp.name, "cert.pem"), os.path.join(tmp.name, "key.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=" + HOST,
                        "-addext", "subjectAltName=DNS:" + HOST, "-keyout", key, "-out", cert],
                       check=True, capture_output=True)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        store = self.site(lambda h: h.reply(200, b"the picture"), tls)
        port = store.server_address[1]
        looked_up, connect = socket.getaddrinfo, socket.create_connection

        def names(host, *args, **kwargs):  # the made-up name has a public address ...
            return looked_up("8.8.8.8" if host == HOST else host, *args, **kwargs)

        def wire(address, *args, **kwargs):  # ... and its line ends at the local server
            return connect(("127.0.0.1", port) if address[0] == HOST else address, *args, **kwargs)

        for code in (301, 302, 303, 307, 308):
            with self.subTest(code=code):
                store.got.clear()
                first = self.first(code, "https://%s:%d/a b.png?signature=abc" % (HOST, port))
                with mock.patch("socket.getaddrinfo", names), mock.patch("socket.create_connection", wire), \
                        safe_http.open_download(
                            urllib.request.Request(first.url + "/?key=" + KEY, headers=KEYED), timeout=5,
                            context=ssl.create_default_context(cafile=cert)) as resp:
                    self.assertEqual(b"the picture", resp.read())
                self.assertEqual(KEY, first.got[0][2]["Token-id"], "the first address still gets the key")
                method, path, headers, body = store.got[0]
                self.assertEqual(("GET", "/a%20b.png?signature=abc"), (method, path))
                self.assertNotIn(KEY, path + str(headers) + repr(body))
                self.assertEqual(("the-caller/1", "image/png"), (headers["User-Agent"], headers["Accept"]))

    def test_a_download_never_goes_to_plain_http_or_inside_this_computer(self):
        port = self.second.server_address[1]
        for to in (self.second.url, "https://127.0.0.1:%d/" % port, "https://localhost:%d/" % port, "https://[::1]:%d/" % port,
                   "https://2130706433:%d/" % port, "https://0.0.0.0/", "https://10.0.0.5/", "https://192.168.1.1/",
                   "https://169.254.169.254/latest/meta-data",
                   "file:///etc/hosts", "ftp://127.0.0.1/x"):
            with self.subTest(to=to):
                error = self.refused(safe_http.open_download,
                                     urllib.request.Request(self.first(302, to).url, headers=KEYED))
                self.assertNotIn(KEY, str(error))

    def test_a_download_stops_going_round_and_sends_no_body_on(self):
        with mock.patch.object(safe_http, "_public_https", return_value=True):
            site = self.site(lambda h: h.reply(302, Location="/again"))
            self.refused(safe_http.open_download, site.url)
            self.assertLess(len(site.got), 12)
            self.refused(safe_http.open_download, urllib.request.Request(self.first(307, self.second.url).url, data=b"x"))

    def test_a_download_without_a_redirect_is_plain(self):
        with safe_http.open_download(self.second.url + "/f", timeout=5) as resp:
            self.assertEqual(b"second", resp.read())

    def test_the_alarm_mail_tool_hands_its_key_to_no_second_address(self):
        spec = importlib.util.spec_from_file_location("mail", os.path.join(ROOT, "tools", "boss-heartbeat-mail.py"))
        mail = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mail)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        account = os.path.join(tmp.name, "account.json")
        pem = subprocess.run(["openssl", "genrsa", "2048"], check=True, capture_output=True, text=True).stdout
        with open(account, "w") as handle:
            json.dump({"client_email": "box@example.test", "private_key": pem}, handle)
        request = urllib.request.Request

        def run(token_code, send_code):
            def answer(h):
                code = token_code if h.path == "/token" else send_code
                h.reply(code, json.dumps({"access_token": KEY}).encode(), Location=self.second.url + h.path)
            google = self.site(answer)
            with mock.patch.object(mail, "TOKEN_URL", google.url + "/token"), \
                    mock.patch("urllib.request.Request", lambda url, *args, **kwargs: request(
                        url.replace("https://gmail.googleapis.com", google.url), *args, **kwargs)), \
                    mock.patch.dict(os.environ, GOOGLE_SA_KEY_FILE=account), \
                    mock.patch("sys.argv", ["mail", "--from", "a@example.test", "--to", "b@example.test", "--subject", "s"]), \
                    mock.patch("sys.stdin", io.StringIO("the boss is silent")), \
                    mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
                rc = mail.main()
                return rc, sys.stderr.getvalue(), google.got

        rc, _, got = run(200, 200)
        self.assertEqual((0, "Bearer " + KEY), (rc, got[1][2]["Authorization"]))
        for code in (301, 302, 303, 307, 308):
            for codes, said in (((200, code), "mail: send failed: HTTPError\n"),
                                ((code, 200), "mail: token request failed: HTTPError\n")):
                with self.subTest(token=codes[0], send=codes[1]):
                    rc, told, _ = run(*codes)
                    self.assertEqual(1, rc)
                    self.assertIn(said, told)
                    self.assertEqual([], self.second.got, "the second address was called")


# ── Guard: a NEW sender with a key needs the shared opener, or a listed reason ────────────────

PLACES = os.path.join(ROOT, "tests", "safe_http_places.txt")
_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".pytest_cache", ".venv", "venv"}
_PY_SENDERS = (
    ("urlopen", re.compile(r"\burlopen\s*\(")),
    ("build_opener", re.compile(r"\bbuild_opener\s*\(")),
    ("requests", re.compile(r"\brequests\.(?:request|get|post|put|patch|delete|head|options)\s*\(")),
    ("requests_session", re.compile(r"\brequests\.Session\s*\(")),
)
_JS_SENDER = re.compile(r"(?<![\w.$])fetch\s*\(")
_CURL = re.compile(r"(?:^|[\s;|&(])curl\b")
_CURL_FOLLOWS = re.compile(r"(?:\s-L\b|\s--location\b|\s-[A-Za-z]*L[A-Za-z]*(?:\s|$))")
_GIT_HELPER = re.compile(r"credential\.helper=!")

def _is_test(rel):
    parts = rel.split("/")
    if any(part in ("tests", "test", "__tests__", "fixtures", "__pycache__") for part in parts[:-1]):
        return True
    name = parts[-1]
    return (name.startswith("test_") or name.endswith("_test.py") or ".test." in name
            or name.startswith("test-") or name.endswith("-test.py"))

def _code_files(tree, exts):
    found = []
    for dirpath, dirnames, filenames in os.walk(tree):
        # A nested checkout (helper-pin-guard puts openclaw-onboarding at the root) is another repository's tree.
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS
                       and not os.path.exists(os.path.join(dirpath, d, ".git"))]
        for name in filenames:
            if not name.endswith(exts):
                continue
            path = os.path.join(dirpath, name)
            if os.path.islink(path):
                continue
            rel = os.path.relpath(path, tree).replace(os.sep, "/")
            if not _is_test(rel):
                found.append((rel, path))
    return sorted(found)

def _without_opener_loader(text):
    """Yield (lineno, line, skipped). The canonical _safe_http() loader body is the opener itself."""
    skipping = False
    for lineno, line in enumerate(text.splitlines(), 1):
        if "def _safe_http():" in line:
            skipping = True
        elif skipping and line.strip() and not line[0].isspace():
            skipping = False
        yield lineno, line, skipping

def sender_hits(tree):
    """Every raw sender in tree's non-test code: (relative path, kind, line number)."""
    hits = []
    for rel, path in _code_files(tree, (".py", ".sh")):
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        for lineno, line, skipped in _without_opener_loader(text):
            snippet = line.strip()
            if skipped or not snippet or snippet.startswith("#"):
                continue
            for kind, pattern in _PY_SENDERS:
                if pattern.search(line):
                    hits.append((rel, kind, lineno))
            if rel.endswith(".sh") and _CURL.search(line) and _CURL_FOLLOWS.search(line):
                hits.append((rel, "curl_redirect", lineno))
            if _GIT_HELPER.search(line):
                hits.append((rel, "git_credential_helper", lineno))
    for rel, path in _code_files(tree, (".js", ".mjs", ".ts", ".tsx", ".jsx")):
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
        for lineno, line in enumerate(lines, 1):
            snippet = line.strip()
            if snippet and not snippet.startswith(("//", "*")) and _JS_SENDER.search(line):
                hits.append((rel, "fetch", lineno))
    return hits

def allowed_places(path=PLACES):
    allowed = {}
    with open(path, encoding="utf-8") as handle:
        for lineno, line in enumerate(handle, 1):
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) != 4 or not parts[3].strip() or not parts[2].isdigit():
                raise AssertionError("bad safe_http_places.txt line %d: %r" % (lineno, line))
            key = (parts[0], parts[1])
            count, why = int(parts[2]), parts[3]
            if key in allowed:
                raise AssertionError("duplicate safe_http_places.txt row: %r" % (key,))
            allowed[key] = (count, why)
    return allowed

def unlisted(hits, allowed):
    """Rows in hits that the allow-list does not cover (missing row, or count over the allowance)."""
    counts = Counter((path, kind) for path, kind, _ in hits)
    return ["%s %s: %d sender(s), allowed %d" % (path, kind, count, allowed.get((path, kind), (0, ""))[0])
            for (path, kind), count in sorted(counts.items())
            if count > allowed.get((path, kind), (0, ""))[0]]

class NoNewKeyedSender(unittest.TestCase):
    def test_every_raw_sender_in_the_tree_is_listed_with_a_reason(self):
        allowed = allowed_places()
        bad = unlisted(sender_hits(ROOT), allowed)
        self.assertEqual([], bad,
                         "a raw sender with no allowed place in tests/safe_http_places.txt (use the shared "
                         "opener, or add the place and why): " + "; ".join(bad))

    def test_a_new_keyed_sender_is_reported(self):
        with tempfile.TemporaryDirectory() as tree:
            with open(os.path.join(tree, "new_sender.py"), "w", encoding="utf-8") as handle:
                handle.write('import urllib.request\nurllib.request.urlopen(urllib.request.Request(url, '
                             'headers={"Authorization": "Bearer x"}))\n')
            with open(os.path.join(tree, "new_page.js"), "w", encoding="utf-8") as handle:
                handle.write('fetch(url, { headers: { Authorization: "Bearer x" } });\n')
            with open(os.path.join(tree, "new_download.sh"), "w", encoding="utf-8") as handle:
                handle.write('curl -L -H "Authorization: Bearer x" "$url"\n')
            with open(os.path.join(tree, "safe_opener.py"), "w", encoding="utf-8") as handle:
                handle.write('def _safe_http():\n    return urllib.request.urlopen(request, *args, **kwargs)\n\n_open_keyed = _safe_http().open_keyed\n')
            # a nested checkout (CI's openclaw-onboarding) is another repository, never scanned
            nested = os.path.join(tree, "other-repo")
            os.makedirs(os.path.join(nested, ".git"))
            with open(os.path.join(nested, "sender.py"), "w", encoding="utf-8") as handle:
                handle.write('import urllib.request\nurllib.request.urlopen(url)\n')
            hits = sender_hits(tree)
            self.assertEqual({("new_sender.py", "urlopen"), ("new_page.js", "fetch"), ("new_download.sh", "curl_redirect")},
                             {(path, kind) for path, kind, _ in hits})
            allowed = {key: (1, "listed") for key in
                       {("new_sender.py", "urlopen"), ("new_page.js", "fetch"), ("new_download.sh", "curl_redirect")}}
            self.assertEqual(3, len(unlisted(hits, {})))
            self.assertEqual([], unlisted(hits, allowed))
            # an allowed count is never a blanket permit: one over the allowance is reported
            allowed[("new_sender.py", "urlopen")] = (0, "no")
            self.assertEqual([("new_sender.py urlopen: 1 sender(s), allowed 0")], unlisted(hits, allowed))

if __name__ == "__main__":
    unittest.main()
