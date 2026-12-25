#!/usr/bin/env python3
"""shared-utils/safe_http.py: a key never reaches the address a redirect names; a download does arrive.

The opener is onboarding's own shared-utils/safe_http.py, byte for byte: change it there, then copy it here.

Two local servers stand in for the service and for the second address. Made-up keys only, no network.
Run: python3 -I tests/test_safe_http.py
"""
import importlib.util
import os
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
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


if __name__ == "__main__":
    unittest.main()
