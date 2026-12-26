#!/usr/bin/env bash
# N10 round-3 regression: first-run dashboard-password ordering.
# Bug (proven on real 9Router 0.6.1): setup minted a password, configure SET
# it, then the token fetch logged in with the factory default "123456" and
# its fallback was skipped because the value WAS "123456" -> 401 -> abort.
# Fix: (1) shell promotes the minted value after configure reports "set";
# (2) token-fetch script also falls back to the stored password file when
# the login value is the factory default. This test extracts the REAL
# token-fetch snippet from setup-macos.sh and runs it against a fake router
# that rejects "123456" after the set - the exact QC scenario.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
S="$HERE/../scripts/setup-macos.sh"
COMMON="$HERE/../scripts/common"
fails=0; ok() { echo "PASS  $1"; }; bad() { echo "FAIL  $1"; fails=$((fails+1)); }

# --- 1. Extract the token-fetch node snippet from setup-macos.sh ----------
SNIP="$(sed -n "/NINEROUTER_DASHBOARD_PW=\"\\\$DASHBOARD_PW\" \"\\\$NODE_BIN\" -e '/,/^  ' 2>/p" "$S" | sed "1d;\$d")"
[ -n "$SNIP" ] && echo "$SNIP" | grep -q "dashboard login failed" || { echo "FAIL  could not extract token-fetch snippet"; exit 1; }
echo "$SNIP" | grep -q "dashboard-password" || bad "snippet lacks stored-password fallback"
echo "$SNIP" | grep -q '!== "123456"' || bad "snippet lacks factory-default fallback"

# --- 2. Promotion block present in setup-macos.sh -------------------------
grep -q 'DASHBOARD_PW="\$DASHBOARD_PW_SET"' "$S" \
  && ok "shell promotes minted password after configure reports set" \
  || bad "shell promotion of minted password missing"

# --- 3. Fake router: rejects 123456 always (post-set state), accepts stored -
FAKE="$(mktemp -d)"
mkdir -p "$FAKE/home/.9router" "$FAKE/common"
printf '%s' "minted-stored-value" > "$FAKE/home/.9router/dashboard-password"
cat > "$FAKE/router.mjs" <<'EOF'
import http from "node:http";
const srv = http.createServer((req, res) => {
  let b = ""; req.on("data", (c) => (b += c));
  req.on("end", () => {
    const j = b ? JSON.parse(b) : {};
    const send = (o) => { res.writeHead(200, { "content-type": "application/json" }); res.end(JSON.stringify(o)); };
    if (req.url === "/api/auth/login") {
      if (j.password === "minted-stored-value") return send({ success: true });
      res.writeHead(401); return res.end(JSON.stringify({ error: "bad password" }));
    }
    if (req.url === "/api/keys") return send({ keys: [{ name: "BlackCEO Claude Code", key: "local-token-abc" }] });
    res.writeHead(404); res.end("{}");
  });
});
srv.listen(0, "127.0.0.1", () => process.stdout.write(String(srv.address().port)));
EOF
cp "$COMMON/nine-router-api.mjs" "$COMMON/safe-fetch.mjs" "$FAKE/common/"
node "$FAKE/router.mjs" > "$FAKE/port.txt" 2> "$FAKE/router.err" &
RPID=$!
sleep 1
PORT="$(cat "$FAKE/port.txt")"
cleanup() { kill "$RPID" 2>/dev/null; rm -rf "$FAKE"; }
trap cleanup EXIT
[ -n "$PORT" ] || { echo "FAIL  fake router did not start: $(cat "$FAKE/router.err")"; exit 1; }

# --- 4. Run extracted snippet with login pw = factory default -------------
# Exact QC scenario: DASHBOARD_PW still "123456" after configure set the
# minted password. The snippet must recover via the stored password file.
OUT="$(cd "$FAKE/common" && HOME="$FAKE/home" NINEROUTER_BASE="http://127.0.0.1:$PORT" NINEROUTER_DASHBOARD_PW="123456" timeout 20 node -e "$SNIP" 2>&1)"; RC=$?
[ $RC -eq 0 ] && [ "$OUT" = "local-token-abc" ] \
  && ok "token fetch falls back to stored password when login is factory default" \
  || bad "token-fetch fallback failed (rc=$RC): $OUT"

[ $fails -eq 0 ] && { echo "ALL PASS"; exit 0; } || { echo "$fails FAILED"; exit 1; }
