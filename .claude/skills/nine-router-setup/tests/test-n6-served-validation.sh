#!/usr/bin/env bash
# N6 residual: test-nine-router.mjs (setup validation/smoke) must FAIL on a
# served-vs-configured mismatch (real 0.6.1: agnes 200000 vs configured
# 256000) and PASS on a clean listing. Runs the REAL smoke script against a
# loopback fake router. Exit code is the verdict.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SMOKE="$HERE/../scripts/common/test-nine-router.mjs"
fails=0; ok() { echo "PASS  $1"; }; bad() { echo "FAIL  $1"; fails=$((fails+1)); }
FAKE="$(mktemp -d)"
cat > "$FAKE/router.mjs" <<'EOF'
import http from "node:http";
const mode = process.argv[2];
const served = (w) => ([
  { id: "agnes/agnes-2.5-flash", caps: { reasoning: true, contextWindow: w } },
  { id: "agnes/agnes-2.5-pro", caps: { reasoning: true, contextWindow: 256000 } },
  { id: "ollama/glm-5.2", caps: { reasoning: true, contextWindow: 1000000 } },
  { id: "ollama/kimi-k2.6", caps: { reasoning: true, contextWindow: 262144 } },
  { id: "ollama/gemma4:31b", caps: { reasoning: false, contextWindow: 262144 } },
  { id: "ollama/deepseek-v4.1-flash", caps: { reasoning: true, contextWindow: 1048576 } },
  { id: "ollama/glm-5.3-flash", caps: { reasoning: true, contextWindow: 1048576 } },
  { id: "ollama/glm-5.3-flash:cloud", caps: { reasoning: true, contextWindow: 1048576 } },
  { id: "ollama/mimo-v2.6-flash", caps: { reasoning: true, contextWindow: 1048576 } },
  { id: "ollama/mimo-v2.6-flash:cloud", caps: { reasoning: true, contextWindow: 1048576 } },
]);
const srv = http.createServer((req, res) => {
  let b = ""; req.on("data", (c) => (b += c));
  req.on("end", () => {
    const send = (o, code = 200) => { res.writeHead(code, { "content-type": "application/json" }); res.end(JSON.stringify(o)); };
    if (req.url === "/api/health") return send({ ok: true });
    if (req.url === "/v1/models") return send({ data: served(mode === "bad" ? 200000 : 256000) });
    if (req.url === "/v1/messages") return send({ content: "ok" });
    res.writeHead(404); res.end("{}");
  });
});
srv.listen(0, "127.0.0.1", () => process.stdout.write(String(srv.address().port)));
EOF
run_case() {
  mode="$1"; expect="$2"
  node "$FAKE/router.mjs" "$mode" > "$FAKE/port.txt" 2> "$FAKE/err.txt" &
  pid=$!; sleep 1
  port="$(cat "$FAKE/port.txt" 2>/dev/null)"
  if [ -z "$port" ]; then echo "FAIL  fake router did not start ($mode): $(cat "$FAKE/err.txt")"; fails=$((fails+1)); kill "$pid" 2>/dev/null; return; fi
  out="$(NINEROUTER_BASE="http://127.0.0.1:$port" NINEROUTER_TOKEN="fixture-token" OLLAMA_PLAN=100 SKIP_DEEPSEEK=1 SKIP_OPENROUTER=1 timeout 30 node "$SMOKE" 2>&1)"; rc=$?
  kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
  if [ "$expect" = "fail" ]; then
    if [ "$rc" -ne 0 ] && printf '%s' "$out" | grep -q "FAIL.*agnes/agnes-2.5-flash"; then
      ok "smoke FAILs on agnes served 200000 vs configured 256000 (rc=$rc)"
    else bad "smoke must FAIL on mismatch (rc=$rc): $out"; fi
  else
    if [ "$rc" -eq 0 ] && printf '%s' "$out" | grep -q "PASS.*agnes/agnes-2.5-flash"; then
      ok "smoke PASSes on clean served listing (rc=$rc)"
    else bad "smoke must PASS on clean listing (rc=$rc): $out"; fi
  fi
}
run_case bad fail
run_case good pass
rm -rf "$FAKE"
[ $fails -eq 0 ] && { echo "ALL PASS"; exit 0; } || { echo "$fails FAILED"; exit 1; }
