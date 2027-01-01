#!/usr/bin/env bash
# Offline test (loopback fake router, no live systems): test-nine-router.mjs on the
# 9Router 0.6.5 served shapes. Covers filed faults
#   0.6.5 served-route fault                     — DeepSeek served under `deepseek/` (0.6.5 alias), Fusion transient 503
#   test-nine-router-served-windows-stale      — provider-catalog windows/levels reported, repo-declared values exact
#   routed-test-vision-png-fixture-corrupt     — CRC-valid 1x1 PNG; a corrupt fixture fails itself before sending
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SMOKE="$HERE/../scripts/common/test-nine-router.mjs"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "PASS  $1"; }; bad() { echo "FAIL  $1"; fail=1; }
node --version >/dev/null 2>&1 || { echo "SKIP: no node"; exit 0; }

cat > "$T/router.mjs" <<'EOF'
import http from "node:http";
const mode = process.argv[2] || "clean";
const five = ["low", "medium", "high", "xhigh", "max"];
const withNone = ["none", "low", "medium", "high", "xhigh", "max"];
const providerRows = [
  // provider-catalog values as a 0.6.5 box actually serves them: none equals the
  // old hardcoded table, and kimi serves its provider set without xhigh.
  { id: "ollama/glm-5.2", caps: { reasoning: true, contextWindow: 1000000 }, thinking_levels: ["high", "xhigh"] },
  { id: "ollama/kimi-k2.6", caps: { reasoning: true, contextWindow: 262144 }, thinking_levels: ["none", "low", "medium", "high", "max"] },
  { id: "ollama/gemma4:31b", caps: { reasoning: false, contextWindow: 128000 } },
  { id: "ollama/deepseek-v4.1-flash", caps: { reasoning: true, contextWindow: 1000000 }, thinking_levels: withNone },
  { id: "ollama/glm-5.3-flash", caps: { reasoning: true, contextWindow: 1048576 }, thinking_levels: mode === "bad" ? five : ["low", "high", "max"] },
  { id: "ollama/glm-5.3-flash:cloud", caps: { reasoning: true, contextWindow: 1048576 }, thinking_levels: ["low", "high", "max"] },
  { id: "ollama/mimo-v2.6-flash", caps: { reasoning: true, contextWindow: 1048576 }, thinking_levels: withNone },
  // ollama/mimo-v2.6-flash:cloud intentionally absent (optional provider model)
];
const agnesWin = mode === "bad" ? 200000 : 256000;
const rows = [
  { id: "agnes/agnes-2.5-flash", caps: { reasoning: true, contextWindow: agnesWin }, thinking_levels: withNone },
  { id: "agnes/agnes-2.5-pro", caps: { reasoning: true, contextWindow: 256000 }, thinking_levels: withNone },
  ...providerRows,
];
if (mode !== "nods") {
  // 0.6.5 serves the built-in DeepSeek provider under its alias `deepseek/`; the
  // old `ds/` prefix 404s. Proves the smoke picks the route the box serves.
  rows.push({ id: "deepseek/deepseek-v4-flash", caps: { reasoning: false, contextWindow: 1000000 } });
  rows.push({ id: "deepseek/deepseek-v4.1-flash", caps: { reasoning: true, contextWindow: 1000000 } });
}
let fusionHits = 0;
const srv = http.createServer((req, res) => {
  let b = ""; req.on("data", (c) => (b += c));
  req.on("end", () => {
    const send = (o, code = 200) => { res.writeHead(code, { "content-type": "application/json" }); res.end(JSON.stringify(o)); };
    if (req.url === "/api/health") return send({ ok: true });
    if (req.url === "/v1/models") return send({ data: rows });
    if (req.url === "/v1/messages") {
      let model = ""; try { model = JSON.parse(b).model || ""; } catch {}
      if (model === "fusion-chain") {
        fusionHits++;
        if (mode !== "nofusionretry" && fusionHits <= 2) return send({ error: "transient" }, 503);
        return send({ content: "ok" });
      }
      if (model.startsWith("ds/")) return send({ error: "unknown model" }, 404);
      return send({ content: "ok" });
    }
    res.writeHead(404); res.end("{}");
  });
});
srv.listen(0, "127.0.0.1", () => process.stdout.write(String(srv.address().port)));
EOF
run_case() { # run_case <mode> <expect_rc> [extra env assignments...]
  local mode="$1" want="$2"; shift 2
  rm -f "$T/port.txt" "$T/err.txt"
  node "$T/router.mjs" "$mode" > "$T/port.txt" 2> "$T/err.txt" &
  local pid=$! i=0
  while [ ! -s "$T/port.txt" ] && [ "$i" -lt 50 ]; do sleep 0.1; i=$((i + 1)); done
  local port; port="$(cat "$T/port.txt" 2>/dev/null)"
  [ -n "$port" ] || { bad "fake router did not start ($mode): $(cat "$T/err.txt")"; kill "$pid" 2>/dev/null; return; }
  OUT="$(env NINEROUTER_BASE="http://127.0.0.1:$port" NINEROUTER_TOKEN="fixture-token" OLLAMA_PLAN=100 \
        SKIP_OPENROUTER=1 NINEROUTER_FUSION_RETRY_MS=10 "$@" node "$SMOKE" 2>&1)"; RC=$?
  kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
  if [ "$want" = 0 ]; then [ "$RC" = 0 ] && ok "$mode: smoke exits 0" || bad "$mode: rc=$RC"; else
    [ "$RC" != 0 ] && ok "$mode: smoke fails (rc=$RC)" || bad "$mode: smoke unexpectedly passed"; fi
}

# 1. Clean 0.6.5 box: deepseek/ alias picked, provider-catalog drift reported (not failed),
#    kimi levels reported, optional absent model INFO, Fusion 503 twice then 200 retried.
run_case clean 0
printf '%s' "$OUT" | grep -q 'PASS  DeepSeek Flash route — HTTP 200 via deepseek/deepseek-v4-flash' && ok "clean: DeepSeek route discovered from /v1/models (0.6.5 deepseek/ alias)" || bad "clean: DeepSeek route not discovered: $(printf '%s' "$OUT" | grep DeepSeek)"
printf '%s' "$OUT" | grep -q 'PASS  DeepSeek Pro route — HTTP 200 via deepseek/deepseek-v4.1-flash' && ok "clean: DeepSeek Pro route uses the served alias" || bad "clean: DeepSeek Pro route wrong"
printf '%s' "$OUT" | grep -q 'PASS  Served window ollama/gemma4:31b — window=128000 (provider catalog; served)' && ok "clean: provider-catalog window drift reported as served, not a stale-table failure" || bad "clean: provider window line wrong: $(printf '%s' "$OUT" | grep 'gemma4')"
printf '%s' "$OUT" | grep -q 'PASS  Served levels ollama/kimi-k2.6 — served=\[none,low,medium,high,max\] (provider catalog; served)' && ok "clean: provider-catalog levels reported as served" || bad "clean: provider levels line wrong: $(printf '%s' "$OUT" | grep 'kimi')"
printf '%s' "$OUT" | grep -q 'INFO  Served window ollama/mimo-v2.6-flash:cloud — absent from live /v1/models (provider catalog model)' && ok "clean: absent optional provider model is INFO, not FAIL" || bad "clean: absent optional model not INFO: $(printf '%s' "$OUT" | grep 'mimo-v2.6-flash:cloud')"
printf '%s' "$OUT" | grep -q 'PASS  Served window agnes/agnes-2.5-flash — window=256000 (want 256000)' && ok "clean: repo-declared agnes window still exact" || bad "clean: agnes window line wrong"
printf '%s' "$OUT" | grep -q 'PASS  Fusion combo (judge responds) — HTTP 200' && ok "clean: Fusion transient 503 retried to 200" || bad "clean: Fusion retry failed"
printf '%s' "$OUT" | grep -q 'PASS  Vision auto-switch smoke — HTTP 200' && ok "clean: CRC-valid 1x1 PNG accepted (vision smoke passes)" || bad "clean: vision smoke failed: $(printf '%s' "$OUT" | grep Vision)"

# 2. Declared values wrong on the box: still a loud FAIL (window + level).
run_case bad 1
printf '%s' "$OUT" | grep -q 'FAIL  Served window agnes/agnes-2.5-flash — window=200000 (want 256000)' && ok "bad: declared agnes window mismatch still FAILs" || bad "bad: agnes mismatch not reported"
printf '%s' "$OUT" | grep -q 'FAIL  Served levels ollama/glm-5.3-flash — served=\[low,medium,high,xhigh,max\] want=\[low,high,max\]' && ok "bad: declared glm level mismatch still FAILs" || bad "bad: glm level mismatch not reported"

# 3. No DeepSeek model served at all: fails naming the lane (never silently skipped).
run_case nods 1
printf '%s' "$OUT" | grep -q 'FAIL  DeepSeek route served — no DeepSeek model in /v1/models' && ok "nods: missing DeepSeek lane FAILs naming /v1/models" || bad "nods: missing lane not named: $(printf '%s' "$OUT" | grep DeepSeek)"

# 4. Broken fixture blames itself, never the provider.
run_case clean 1 NINEROUTER_VISION_PNG_B64="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
printf '%s' "$OUT" | grep -q 'FAIL  Vision fixture PNG valid — fixture rejected before sending: chunk IDAT CRC mismatch' && ok "corrupt PNG fixture: reports itself (IDAT CRC mismatch) before sending" || bad "corrupt PNG: wrong verdict: $(printf '%s' "$OUT" | grep Vision)"
printf '%s' "$OUT" | grep -q 'FAIL  Vision auto-switch smoke' && bad "corrupt PNG: provider was still blamed" || ok "corrupt PNG: provider blame line absent"

[ "$fail" = 0 ] && { echo "ALL PASS"; exit 0; } || { echo "FAILED"; exit 1; }
