#!/usr/bin/env bash
# test-n11-durable-patch.sh — N11 loopback fixtures only (no client box, no
# real router). Proves:
#   1. lvl-caps chunk patch: apply -> marker + edits; second apply = zero
#      diff (idempotent); anchorless pkg = undetermined (2), loud.
#      N11 r3 (QC D4): drifted mimo/glm-5.2 row or missing insert anchor
#      refuses (2) writing nothing; stamped-but-incomplete refuses (2).
#   2. ensure-reasoning per-provider levels: Ollama GLM 5.3 Flash kv row
#      serves exactly low/high/max (xhigh/medium removed), idempotent.
#   3. Served check (test-nine-router.mjs against a fake router): levels
#      mismatch FAILs naming model + served-vs-expected; clean PASSes.
#   4. Vision route follows the LIVE capacity setting (configure test
#      harness nin001-configure.test.mjs N7/N11 case — run separately in
#      the shared suite; here the writer seam is pinned by asserting the
#      configure source derives routes.vision from mergedCapacity).
# Exit code is the verdict.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SKILL="$(cd "$HERE/.." && pwd)"
fails=0; ok() { echo "PASS  $1"; }; bad() { echo "FAIL  $1"; fails=$((fails+1)); }
LVL="$SKILL/scripts/common/fix-9router-lvl-caps.mjs"
ENS="$SKILL/scripts/common/ensure-reasoning.mjs"
SMOKE="$SKILL/scripts/common/test-nine-router.mjs"
CFG="$SKILL/scripts/common/configure-nine-router.mjs"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT

# --- 1. chunk patch idempotency + marker + loud undetermined ---
PKG="$TMP/pkg"; CH="$PKG/app/.next-cli-build/server/chunks"
mkdir -p "$CH"
cat > "$CH/3100.js" <<'EOF'
for(let b of x){let a={};for(let[c,d]of Object.entries(b.caps||{}))!0===d&&(a[c]=!0);}
EOF
cat > "$CH/24.js" <<'EOF'
function y(a,b,c,d){let j=("u"<typeof globalThis?w:globalThis.__9rCustomCapsSource||null)?.getDeclaredCaps(d,c);if(j)for(let a of Object.keys(j))"boolean"==typeof e[a]&&(e[a]=!0);return e}
EOF
cat > "$CH/7843.js" <<'EOF'
let o=[{pattern:"*deepseek-flash*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]},{pattern:"*glm-5.3*",levels:["low","high","max"]}];
EOF
cat > "$CH/7220.js" <<'EOF'
let a=(0,z.aggregateComboCapabilities)(b.models,q,E);a&&(c.capabilities=a);
EOF
node "$LVL" --pkg "$PKG" --quiet >/dev/null 2>&1; rc1=$?
marks="$(grep -l 'lvl-caps-v1' "$CH"/*.js | wc -l | tr -d ' ')"
snap1="$(cat "$CH"/3100.js "$CH"/24.js "$CH"/7843.js "$CH"/7220.js | shasum | cut -d' ' -f1)"
node "$LVL" --pkg "$PKG" --quiet >/dev/null 2>&1; rc2=$?
snap2="$(cat "$CH"/3100.js "$CH"/24.js "$CH"/7843.js "$CH"/7220.js | shasum | cut -d' ' -f1)"
mimo_count="$(grep -o '\*mimo\*v2.6\*' "$CH/7843.js" | wc -l | tr -d ' ')"
if [ "$rc1" -eq 10 ] && [ "$rc2" -eq 0 ] && [ "$snap1" = "$snap2" ] && [ "$marks" = "4" ] && [ "$mimo_count" = "1" ]; then
  ok "chunk patch: apply=10, second=0 zero-diff, 4 files marked, mimo row once"
else
  bad "chunk patch idempotency: rc1=$rc1 rc2=$rc2 marks=$marks mimo=$mimo_count"
fi
node "$LVL" --check --pkg "$PKG" --quiet >/dev/null 2>&1; rc3=$?
[ "$rc3" -eq 0 ] && ok "chunk patch --check after apply exits 0" || bad "chunk patch --check rc=$rc3"
BARE="$TMP/bare"; mkdir -p "$BARE/app/.next-cli-build/server/chunks"
printf 'let x=1;\n' > "$BARE/app/.next-cli-build/server/chunks/9999.js"
node "$LVL" --check --pkg "$BARE" --quiet >/dev/null 2>&1; rc4=$?
[ "$rc4" -eq 2 ] && ok "anchorless pkg undetermined (2), no silent pass" || bad "anchorless pkg rc=$rc4 want 2"

# --- 1b. N11 r3 (QC D4): shape drift refuses loudly, writes nothing ---
lvl_row() { grep -o '{provider:"ollama",pattern:"\*glm-5.2\*"' "$1" 2>/dev/null | wc -l | tr -d ' '; }
drift_case() {
  # $1 = name, $2 = chunk body; wants apply=2, --check=2, byte-identical file.
  name="$1"; body="$2"
  D="$TMP/$name"; mkdir -p "$D/app/.next-cli-build/server/chunks"
  printf '%s\n' "$body" > "$D/app/.next-cli-build/server/chunks/7843.js"
  printf 'for(let b of x){let a={};for(let[c,d]of Object.entries(b.caps||{}))!0===d&&(a[c]=!0);}\n' > "$D/app/.next-cli-build/server/chunks/3100.js"
  before="$(shasum "$D/app/.next-cli-build/server/chunks/7843.js" "$D/app/.next-cli-build/server/chunks/3100.js" | shasum | cut -d' ' -f1)"
  node "$LVL" --pkg "$D" --quiet >/dev/null 2>&1; drc=$?
  node "$LVL" --check --pkg "$D" --quiet >/dev/null 2>&1; dcc=$?
  after="$(shasum "$D/app/.next-cli-build/server/chunks/7843.js" "$D/app/.next-cli-build/server/chunks/3100.js" | shasum | cut -d' ' -f1)"
  if [ "$drc" -eq 2 ] && [ "$dcc" -eq 2 ] && [ "$before" = "$after" ]; then
    ok "D4 $name: apply=2 check=2 pkg untouched"
  else
    bad "D4 $name: apply_rc=$drc check_rc=$dcc changed=$([ "$before" = "$after" ] && echo no || echo yes)"
  fi
}
drift_case drift-mimo 'let o=[{pattern:"*deepseek-flash*",levels:["none","low"]},{pattern:"*mimo*v2.6*",levels:["none","minimal","low","medium","high"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];'
drift_case drift-glm52 'let o=[{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high"]}];'
drift_case drift-anchor 'let p=[{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];'
drift_case half-stamped 'let o=[{pattern:"*agnes*",levels:["none","low","medium","high","xhigh","max"]}/*lvl-caps-v1*/,{pattern:"*nemotron*",levels:["none","low","medium","high","xhigh","max"]},{pattern:"*mimo*v2.6*",levels:["none","low","medium","high","xhigh"]},{provider:"codebuddy-cn",pattern:"glm-5.2",levels:["high","xhigh"]}];'
[ "$(lvl_row "$CH/7843.js")" = "1" ] && ok "main fixture: ollama glm-5.2 row landed exactly once (N11 r3)" || bad "main fixture ollama glm-5.2 row count=$(lvl_row "$CH/7843.js")"

# --- 2. per-provider levels in kv (GLM Ollama = low/high/max exactly) ---
H2="$TMP/home"; mkdir -p "$H2/.9router/db"
python3 - "$H2/.9router/db/data.sqlite" <<'PY'
import sqlite3, json, sys
db = sqlite3.connect(sys.argv[1])
db.execute("CREATE TABLE kv(scope TEXT, key TEXT, value TEXT)")
rows = [
    ("ollama|glm-5.3-flash:cloud|llm", {"id": "glm-5.3-flash:cloud", "contextWindow": 128000, "compat": {"supportedReasoningEfforts": ["low", "medium", "high", "xhigh", "max"]}}),
    ("agnes|agnes-2.5-flash|llm", {"id": "agnes-2.5-flash", "contextWindow": 128000}),
]
for k, v in rows:
    db.execute("INSERT INTO kv VALUES('customModels', ?, ?)", (k, json.dumps(v)))
db.commit()
PY
HOME="$H2" node "$ENS" >/dev/null 2>&1; ecr=$?
glm="$(python3 -c 'import sqlite3,sys,json;db=sqlite3.connect(sys.argv[1]);r=db.execute("SELECT value FROM kv WHERE key=?",("ollama|glm-5.3-flash:cloud|llm",)).fetchone();print(json.loads(r[0])["compat"]["supportedReasoningEfforts"])' "$H2/.9router/db/data.sqlite")"
ag="$(python3 -c 'import sqlite3,sys,json;db=sqlite3.connect(sys.argv[1]);r=db.execute("SELECT value FROM kv WHERE key=?",("agnes|agnes-2.5-flash|llm",)).fetchone();print(json.loads(r[0])["compat"]["supportedReasoningEfforts"])' "$H2/.9router/db/data.sqlite")"
check_out="$(HOME="$H2" node "$ENS" --check 2>&1)"; ccr=$?
if [ "$ecr" -eq 0 ] && [ "$glm" = "['low', 'high', 'max']" ] && [ "$ag" = "['low', 'medium', 'high', 'xhigh', 'max']" ] && [ "$ccr" -eq 0 ]; then
  ok "kv levels: glm=low/high/max exactly, agnes=5 levels, --check clean"
else
  bad "kv levels: rc=$ecr glm=$glm agnes=$ag check_rc=$ccr out=$check_out"
fi

# --- 3. served check via smoke against loopback fake router ---
cat > "$TMP/fake.mjs" <<'EOF'
import http from "node:http";
const mode = process.argv[2];
const five = ["low", "medium", "high", "xhigh", "max"];
// N11 r2 (QC D1): author the REAL shipped shape — 'none' prepended by the
// resolver on five-level models; glm-5.2 serves its real high/xhigh set.
// A none-free fixture masked the false-FAIL on correctly patched boxes.
const withNone = ["none", "low", "medium", "high", "xhigh", "max"];
const rows = [
  { id: "agnes/agnes-2.5-flash", caps: { reasoning: true, contextWindow: 256000 }, thinking_levels: withNone },
  { id: "agnes/agnes-2.5-pro", caps: { reasoning: true, contextWindow: 256000 }, thinking_levels: withNone },
  { id: "ollama/glm-5.2", caps: { reasoning: true, contextWindow: 1000000 }, thinking_levels: ["high", "xhigh"] },
  { id: "ollama/kimi-k2.6", caps: { reasoning: true, contextWindow: 262144 }, thinking_levels: withNone },
  { id: "ollama/gemma4:31b", caps: { reasoning: false, contextWindow: 262144 } },
  { id: "ollama/deepseek-v4.1-flash", caps: { reasoning: true, contextWindow: 1048576 }, thinking_levels: withNone },
  { id: "ollama/glm-5.3-flash", caps: { reasoning: true, contextWindow: 1048576 }, thinking_levels: mode === "bad" ? five : ["low", "high", "max"] },
  { id: "ollama/glm-5.3-flash:cloud", caps: { reasoning: true, contextWindow: 1048576 }, thinking_levels: ["low", "high", "max"] },
  { id: "ollama/mimo-v2.6-flash", caps: { reasoning: true, contextWindow: 1048576 }, thinking_levels: withNone },
  { id: "ollama/mimo-v2.6-flash:cloud", caps: { reasoning: true, contextWindow: 1048576 }, thinking_levels: withNone },
];
const srv = http.createServer((req, res) => {
  let b = ""; req.on("data", (c) => (b += c));
  req.on("end", () => {
    const send = (o, code = 200) => { res.writeHead(code, { "content-type": "application/json" }); res.end(JSON.stringify(o)); };
    if (req.url === "/api/health") return send({ ok: true });
    if (req.url === "/v1/models") return send({ data: rows });
    if (req.url === "/v1/messages") return send({ content: "ok" });
    res.writeHead(404); res.end("{}");
  });
});
srv.listen(0, "127.0.0.1", () => process.stdout.write(String(srv.address().port)));
EOF
run_served() {
  mode="$1"
  node "$TMP/fake.mjs" "$mode" > "$TMP/port.txt" 2> "$TMP/err.txt" &
  pid=$!; sleep 1
  port="$(cat "$TMP/port.txt" 2>/dev/null)"
  out="$(NINEROUTER_BASE="http://127.0.0.1:$port" NINEROUTER_TOKEN="fixture-token" OLLAMA_PLAN=100 SKIP_DEEPSEEK=1 SKIP_OPENROUTER=1 timeout 30 node "$SMOKE" 2>&1)"; rc=$?
  kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
  printf '%s\n%s' "$rc" "$out"
}
bad_out="$(run_served bad)"; bad_rc="$(printf '%s' "$bad_out" | head -n 1)"
if [ "$bad_rc" != "0" ] && printf '%s' "$bad_out" | grep -q "FAIL.*Served levels ollama/glm-5.3-flash" && printf '%s' "$bad_out" | grep -q "served=\[low,medium,high,xhigh,max\] want=\[low,high,max\]"; then
  ok "served check FAILs on glm xhigh served, names served-vs-expected"
else
  bad "served bad case: rc=$bad_rc out=$bad_out"
fi
good_out="$(run_served good)"; good_rc="$(printf '%s' "$good_out" | head -n 1)"
if [ "$good_rc" = "0" ] && printf '%s' "$good_out" | grep -q "PASS.*Served levels ollama/glm-5.3-flash" && printf '%s' "$good_out" | grep -q "PASS.*Served levels agnes/agnes-2.5-flash.*served=\[none,low,medium,high,xhigh,max\]"; then
  ok "served check PASSes on patched fixture incl. real [none,...] shape (N11 r2)"
else
  bad "served good case: rc=$good_rc out=$good_out"
fi

# --- 4. vision route derives from live capacity setting (source pin) ---
if grep -q "mergedCapacity.vision.models\[0\]" "$CFG" && grep -q "RESOLVED_ROUTES.vision = liveVision" "$CFG"; then
  ok "session vision route derived from live mergedCapacity vision models"
else
  bad "vision derivation pin missing in configure-nine-router.mjs"
fi

rm -rf "$TMP"; trap - EXIT
[ $fails -eq 0 ] && { echo "ALL PASS"; exit 0; } || { echo "$fails FAILED"; exit 1; }
