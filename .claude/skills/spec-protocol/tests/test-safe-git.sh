#!/usr/bin/env bash
# tools/safe-git.sh: the GitHub token never reaches the address a redirect names; git itself still works with it.
# Two local servers (127.0.0.1 only): one answers every request with a redirect, the other asks for a password and
# notes whether it got one. A made-up token only. Control: the same call without http.followRedirects=false DOES
# hand the token to the second server (so the instrument works).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/../tools/safe-git.sh" || { echo "FAIL  tools/safe-git.sh is missing"; exit 1; }
command -v python3 >/dev/null && command -v git >/dev/null || { echo "FAIL  python3 and git are required"; exit 1; }
T="$(mktemp -d "${TMPDIR:-/tmp}/safe-git.XXXXXX")" || exit 1
PIDS=()
trap '{ kill "${PIDS[@]}"; wait; } 2>/dev/null; rm -rf "$T"' EXIT
FAILS=0
ok() { echo "PASS  $1"; }
no() { echo "FAIL  $1"; FAILS=$((FAILS + 1)); }
wait_for() { local n=0; while [ ! -s "$1" ] && [ $n -lt 100 ]; do sleep 0.1; n=$((n + 1)); done; [ -s "$1" ] || { echo "FAIL  a local server did not start"; exit 1; }; }
export GIT_CONFIG_SYSTEM=/dev/null GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0

python3 -I - "$T" >/dev/null 2>&1 <<'PY' &
import base64, http.server, os, socketserver, sys, threading
out = sys.argv[1]
class Server(http.server.HTTPServer):
    def server_bind(self):                         # HTTPServer looks its own name up; no lookups here
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]
class Second(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _go(self):
        got = base64.b64decode(self.headers.get("Authorization", "")[6:]).decode()
        open(out + "/second.log", "a").write((got or "asked") + "\n")
        self.send_response(401); self.send_header("WWW-Authenticate", 'Basic realm="second"')
        self.send_header("Content-Length", "0"); self.end_headers()
    do_GET = do_POST = _go
second = Server(("127.0.0.1", 0), Second)
class First(Second):
    def _go(self):
        self.send_response(302); self.send_header("Location", "http://127.0.0.1:%d%s" % (second.server_address[1], self.path))
        self.send_header("Content-Length", "0"); self.end_headers()
    do_GET = do_POST = _go
threading.Thread(target=second.serve_forever, daemon=True).start()
first = Server(("127.0.0.1", 0), First)
open(out + "/tmp", "w").write(str(first.server_address[1])); os.rename(out + "/tmp", out + "/first.port")
first.serve_forever()
PY
PIDS+=($!)
wait_for "$T/first.port"
MOVED="http://127.0.0.1:$(cat "$T/first.port")/r.git"

FOLLOWS=(); for a in "${SAFE_GIT[@]}"; do [ "$a" = http.followRedirects=false ] && a=advice.detachedHead=false; FOLLOWS+=("$a"); done
GH_TOKEN=tok123 "${FOLLOWS[@]}" ls-remote "$MOVED" >/dev/null 2>&1
grep -qx 'x-access-token:tok123' "$T/second.log" 2>/dev/null && ok "control: without the setting the second address gets the token" \
  || no "control: the second address never got the token - the test instrument is broken"
rm -f "$T/second.log"

OUT="$(GH_TOKEN=tok123 "${SAFE_GIT[@]}" ls-remote "$MOVED" 2>&1)"; RC=$?
[ ! -e "$T/second.log" ] && ok "SAFE_GIT: the second address is never called" || no "SAFE_GIT: the second address was called ($(tr '\n' ' ' < "$T/second.log"))"
if [ $RC -ne 0 ] && grep -q 302 <<<"$OUT" && ! grep -q tok123 <<<"$OUT"; then ok "SAFE_GIT: git stops with a plain error (rc=$RC: $OUT)"; else no "SAFE_GIT: rc=$RC: $OUT"; fi

# the functions of the three tools that send the token, cut out of their files (as test-token-helper-keychain.sh does)
sends() { # sends <tool file> <function> <call>
  local src; src="$(awk -v n="$2" '$0 ~ "^"n"\\(\\) *\\{" {p=1} p {print} p && /^\}/ {exit}' "$HERE/../tools/$1")"
  rm -f "$T/second.log"
  OUT="$( (eval "$src"; eval "$3") 2>&1)"; RC=$?
  if [ -n "$src" ] && [ $RC -ne 0 ] && grep -q 302 <<<"$OUT" && [ ! -e "$T/second.log" ]; then ok "$1 $2: stops at a redirect, the second address is never called"
  else no "$1 $2: rc=$RC second address: $(tr '\n' ' ' < "$T/second.log" 2>/dev/null): $OUT"; fi
}
sends merge-train.sh remote_git 'OPTOK=tok123; remote_git ls-remote "$MOVED"'
sends release.sh remote_git 'OPTOK=tok123; remote_git ls-remote "$MOVED"'
sends watch-tick.sh sw_net 'RP_TOK=(1); RP_ROOT=("$T"); SW_TOKEN=tok123; SWEEP_NET_TIMEOUT=30; sw_net 0 ls-remote "$MOVED"'

# no redirect: a push with the token lands, through perl's alarm too (how watch-tick.sh runs it)
mkdir "$T/srv"; git init -q --bare "$T/srv/r.git"; git -C "$T/srv/r.git" config http.receivepack true
git init -q "$T/work"; git -C "$T/work" -c user.email=t@example.test -c user.name=t commit -q --allow-empty -m init
python3 -I "$HERE/fixtures/git-http-auth-server.py" "$T/srv" "$T/port" >/dev/null 2>&1 &
PIDS+=($!)
wait_for "$T/port"
URL="http://127.0.0.1:$(cat "$T/port")/r.git"
if GH_TOKEN=tok123 "${SAFE_GIT[@]}" -C "$T/work" push -q "$URL" HEAD:refs/heads/one \
  && GH_TOKEN=tok123 perl -e 'alarm shift; exec @ARGV' 30 "${SAFE_GIT[@]}" -C "$T/work" ls-remote "$URL" refs/heads/one | grep -q .
then ok "SAFE_GIT: a push and a look with the token work"; else no "SAFE_GIT: a push or a look with the token failed"; fi

[ "$FAILS" -eq 0 ] && { echo "ALL SAFE-GIT CHECKS PASSED"; exit 0; } || { echo "$FAILS SAFE-GIT CHECK(S) FAILED"; exit 1; }
