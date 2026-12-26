#!/usr/bin/env python3
"""Local smart-HTTP git server (git-http-backend behind HTTP Basic auth), test fixture only.
usage: git-http-auth-server.py <project_root> <portfile>
Binds 127.0.0.1 on a free port, writes the port to <portfile>. Any user name is accepted; the password must be
the literal fixture value "tok123" (a fake, never a real token)."""
import base64, os, socketserver, subprocess, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

class Server(HTTPServer):
    def server_bind(self):                         # HTTPServer looks its own name up; no lookups here
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

ROOT, PORTFILE = sys.argv[1], sys.argv[2]
BACKEND = subprocess.check_output(["git", "--exec-path"], text=True).strip() + "/git-http-backend"

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    def log_message(self, *a): pass
    def _go(self):
        auth = self.headers.get("Authorization", "")
        ok = False
        if auth.startswith("Basic "):
            try: ok = base64.b64decode(auth[6:]).decode().split(":", 1)[1] == "tok123"
            except Exception: ok = False
        if not ok:
            self.send_response(401); self.send_header("WWW-Authenticate", 'Basic realm="x"')
            self.send_header("Content-Length", "0"); self.end_headers(); return
        path, _, qs = self.path.partition("?")
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        env = dict(os.environ, GIT_PROJECT_ROOT=ROOT, GIT_HTTP_EXPORT_ALL="1", REQUEST_METHOD=self.command,
                   PATH_INFO=path, QUERY_STRING=qs, CONTENT_TYPE=self.headers.get("Content-Type", ""),
                   CONTENT_LENGTH=str(len(body)), REMOTE_USER="u", GIT_HTTP_MAX_REQUEST_BUFFER="100M")
        if self.headers.get("Content-Encoding"): env["HTTP_CONTENT_ENCODING"] = self.headers["Content-Encoding"]
        p = subprocess.run([BACKEND], input=body, env=env, capture_output=True)
        head, _, out = p.stdout.partition(b"\r\n\r\n")
        status = 200
        hdrs = []
        for line in head.decode().split("\r\n"):
            k, _, v = line.partition(": ")
            if k.lower() == "status": status = int(v.split()[0])
            elif k: hdrs.append((k, v))
        self.send_response(status)
        for k, v in hdrs: self.send_header(k, v)
        self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    do_GET = do_POST = _go

s = Server(("127.0.0.1", 0), H)
open(PORTFILE, "w").write(str(s.server_address[1]))
s.serve_forever()
