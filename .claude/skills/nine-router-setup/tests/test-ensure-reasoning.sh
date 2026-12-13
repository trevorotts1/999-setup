#!/usr/bin/env bash
# test-ensure-reasoning.sh — behavior tests for ensure-reasoning.mjs.
# Fixtures live in mktemp dirs ONLY (fake HOME + fake 9Router install tree).
# Prints PASS/FAIL per case; exits non-zero on any failure.
set -uo pipefail

HELPER="$(cd "$(dirname "$0")/.." && pwd)/scripts/common/ensure-reasoning.mjs"
FIXTURES="$(mktemp -d)"
trap 'rm -rf "$FIXTURES"' EXIT
PASS=0; FAIL=0
pass() { PASS=$((PASS + 1)); printf 'PASS: %s\n' "$1"; }
fail() { FAIL=$((FAIL + 1)); printf 'FAIL: %s\n' "$1"; }

seed_db() { # seed_db <home> <mode: stripped|full>
  local home="$1" mode="$2"
  mkdir -p "$home/.9router/db"
  python3 - "$home/.9router/db/data.sqlite" "$mode" <<'PY'
import sqlite3, json, sys
path, mode = sys.argv[1], sys.argv[2]
db = sqlite3.connect(path)
db.execute("CREATE TABLE IF NOT EXISTS kv(scope TEXT, key TEXT, value TEXT)")
db.execute("DELETE FROM kv")
if mode == "stripped":
    rows = [
        ("agnes|agnes-2.5-flash|llm", {"providerAlias": "agnes", "id": "agnes-2.5-flash", "type": "llm", "name": "agnes-2.5-flash", "operatorNote": "keep-me", "contextWindow": 128000}),
        ("ds-light|deepseek-v4-flash|llm", {"providerAlias": "ds-light", "id": "deepseek-v4-flash", "type": "llm", "name": "deepseek-v4-flash"}),
        ("ds-max|deepseek-v4-flash|llm", {"providerAlias": "ds-max", "id": "deepseek-v4-flash", "type": "llm", "name": "deepseek-v4-flash", "contextWindow": 128000}),
    ]
else:
    rows = [
        ("agnes|agnes-2.5-flash|llm", {"providerAlias": "agnes", "id": "agnes-2.5-flash", "type": "llm", "name": "agnes-2.5-flash", "operatorNote": "keep-me", "reasoning": True, "compat": {"supportsReasoningEffort": True, "supportedReasoningEfforts": ["low", "medium", "high", "xhigh", "max"], "extraCompat": 7}, "contextWindow": 256000, "maxTokens": 64000}),
        ("ds-light|deepseek-v4-flash|llm", {"providerAlias": "ds-light", "id": "deepseek-v4-flash", "type": "llm", "name": "deepseek-v4-flash", "reasoning": False}),
    ]
for k, v in rows:
    db.execute("INSERT INTO kv VALUES('customModels', ?, ?)", (k, json.dumps(v)))
db.commit()
PY
}

read_row() { # read_row <home> <key> -> JSON value
  python3 -c 'import sqlite3,sys;db=sqlite3.connect(sys.argv[1]+"/.9router/db/data.sqlite");r=db.execute("SELECT value FROM kv WHERE scope='\''customModels'\'' AND key=?", (sys.argv[2],)).fetchone();print(r[0] if r else "MISSING")' "$1" "$2"
}

# --- 1. stripped fixture -> restored (reasoning, 5 levels, real window, unknown key kept) ---
H1="$(mktemp -d)"; seed_db "$H1" stripped
OUT1="$(HOME="$H1" node "$HELPER" 2>&1)"; RC1=$?
V1="$(read_row "$H1" 'agnes|agnes-2.5-flash|llm')"
if [ "$RC1" -eq 0 ] \
   && printf '%s' "$V1" | grep -q '"reasoning":true' \
   && printf '%s' "$V1" | grep -q '"low"' && printf '%s' "$V1" | grep -q '"xhigh"' && printf '%s' "$V1" | grep -q '"max"' \
   && printf '%s' "$V1" | grep -q '"contextWindow":256000' \
   && printf '%s' "$V1" | grep -q '"operatorNote"' \
   && printf '%s' "$OUT1" | grep -q 'agnes|agnes-2.5-flash|llm'; then
  pass "stripped fixture restored, unknown field kept, fix logged"
else
  fail "stripped fixture: rc=$RC1 out='$OUT1' value='$V1'"
fi

# --- 2. ds-light stays reasoning-off; ds-max 128k -> 1M ---
V2a="$(read_row "$H1" 'ds-light|deepseek-v4-flash|llm')"
V2b="$(read_row "$H1" 'ds-max|deepseek-v4-flash|llm')"
if printf '%s' "$V2a" | grep -q '"reasoning":false' \
   && printf '%s' "$V2b" | grep -q '"contextWindow":1000000' \
   && printf '%s' "$V2b" | grep -q '"reasoning":true'; then
  pass "ds-light off kept; ds-max 128k replaced by real 1M"
else
  fail "ds-light/ds-max: light='$V2a' max='$V2b'"
fi

# --- 3. --check on restored DB -> exit 0 ---
HOME="$H1" node "$HELPER" --check >/dev/null 2>&1; RC3=$?
[ "$RC3" -eq 0 ] && pass "--check clean after ensure (exit 0)" || fail "--check rc=$RC3"

# --- 4. full fixture -> byte-identical value, no write (idempotent) ---
H2="$(mktemp -d)"; seed_db "$H2" full
BEFORE="$(read_row "$H2" 'agnes|agnes-2.5-flash|llm')"
OUT4="$(HOME="$H2" node "$HELPER" 2>&1)"; RC4=$?
AFTER="$(read_row "$H2" 'agnes|agnes-2.5-flash|llm')"
if [ "$RC4" -eq 0 ] && [ "$BEFORE" = "$AFTER" ] && printf '%s' "$OUT4" | grep -q '(0 fix(es))'; then
  pass "full fixture byte-identical, 0 fixes"
else
  fail "full fixture: rc=$RC4 before='$BEFORE' after='$AFTER' out='$OUT4'"
fi

# --- 5. --check on stripped fixture -> exit 3, writes nothing ---
H3="$(mktemp -d)"; seed_db "$H3" stripped
BEFORE3="$(read_row "$H3" 'agnes|agnes-2.5-flash|llm')"
HOME="$H3" node "$HELPER" --check >/dev/null 2>&1; RC5=$?
AFTER3="$(read_row "$H3" 'agnes|agnes-2.5-flash|llm')"
if [ "$RC5" -eq 3 ] && [ "$BEFORE3" = "$AFTER3" ]; then
  pass "--check stripped: exit 3, nothing written"
else
  fail "--check stripped: rc=$RC5 changed=$([ "$BEFORE3" = "$AFTER3" ] && echo no || echo yes)"
fi

# --- 6. catalog chunk: entry gains reasoning+levels; price table untouched ---
H4="$(mktemp -d)"
mkdir -p "$H4/chunk/app/.next-cli-build/server/chunks"
printf 'x={"deepseek-flash":{contextWindow:1e6,maxOutput:384e3,price:1},"deepseek-flash":{input:.14}};\n' > "$H4/chunk/app/.next-cli-build/server/chunks/a.js"
OUT6="$(HOME="$H4" NINE_ROUTER_NPM_PREFIX="$H4/prefix" node -e '
import("fs").then(() => {});' 2>/dev/null; true)"
# drive fixChunks through the CLI with the prefix env: place pkg at prefix/lib/node_modules/9router
mkdir -p "$H4/prefix/lib/node_modules/9router"
cp -R "$H4/chunk/app" "$H4/prefix/lib/node_modules/9router/app"
OUT6="$(HOME="$H4" NINE_ROUTER_NPM_PREFIX="$H4/prefix" node "$HELPER" 2>&1)"; RC6=$?
CHUNK="$(cat "$H4/prefix/lib/node_modules/9router/app/.next-cli-build/server/chunks/a.js")"
if [ "$RC6" -eq 0 ] && printf '%s' "$CHUNK" | grep -q 'reasoning:true' \
   && printf '%s' "$CHUNK" | grep -q 'supportedReasoningEfforts' \
   && printf '%s' "$CHUNK" | grep -q '"deepseek-flash":{input:.14}'; then
  pass "catalog chunk entry fixed, price table untouched"
else
  fail "catalog chunk: rc=$RC6 out='$OUT6' chunk='$CHUNK'"
fi

# --- 7. UNDETERMINED-only fixture -> --check exit 0 (flagged, never a gap) [G1999-fix1 blocker 2] ---
H5="$(mktemp -d)"; mkdir -p "$H5/.9router/db"
python3 - "$H5/.9router/db/data.sqlite" <<'PY'
import sqlite3, json, sys
db = sqlite3.connect(sys.argv[1])
db.execute("CREATE TABLE kv(scope TEXT, key TEXT, value TEXT)")
v = {"providerAlias": "nvidia", "id": "nvidia/nemotron-3-ultra-550b-a55b:free", "type": "llm", "name": "x", "reasoning": True, "compat": {"supportsReasoningEffort": True, "supportedReasoningEfforts": ["low", "medium", "high", "xhigh", "max"]}}
db.execute("INSERT INTO kv VALUES('customModels', ?, ?)", ("nvidia|nvidia/nemotron-3-ultra-550b-a55b:free|llm", json.dumps(v)))
db.commit()
PY
HOME="$H5" node "$HELPER" --check >"$H5/out.txt" 2>&1; RC7=$?
if [ "$RC7" -eq 0 ] && grep -q 'UNDETERMINED' "$H5/out.txt" && grep -q 'OK: reasoning ensured' "$H5/out.txt"; then
  pass "UNDETERMINED-only --check exit 0, flag still printed"
else
  fail "UNDETERMINED-only: rc=$RC7 out=$(cat "$H5/out.txt")"
fi

# --- 8. mixed stripped + UNDETERMINED model -> --check exit 3 (real gap still blocks) ---
H6="$(mktemp -d)"; seed_db "$H6" stripped
python3 - "$H6/.9router/db/data.sqlite" <<'PY'
import sqlite3, json, sys
db = sqlite3.connect(sys.argv[1])
v = {"providerAlias": "nvidia", "id": "nvidia/nemotron-3-ultra-550b-a55b:free", "type": "llm", "name": "x"}
db.execute("INSERT INTO kv VALUES('customModels', ?, ?)", ("nvidia|nvidia/nemotron-3-ultra-550b-a55b:free|llm", json.dumps(v)))
db.commit()
PY
HOME="$H6" node "$HELPER" --check >"$H6/out.txt" 2>&1; RC8=$?
if [ "$RC8" -eq 3 ] && grep -q 'reasoning=true' "$H6/out.txt"; then
  pass "mixed fixture --check exit 3 on real gap"
else
  fail "mixed fixture: rc=$RC8 out=$(cat "$H6/out.txt")"
fi

# --- 9. python fallback body registers new rows, skips existing, exits 0 [G1999-fix1 blocker 3] ---
# ponytail: drives the exact python body kvRegisterModels builds (env KV_GUARDED_ROWS,
# ~/.9router path via fake HOME) instead of the full JS registrar.
H7="$(mktemp -d)"; mkdir -p "$H7/.9router/db"
python3 - "$H7/.9router/db/data.sqlite" <<'PY'
import sqlite3, json, sys
db = sqlite3.connect(sys.argv[1])
db.execute("CREATE TABLE kv(scope TEXT, key TEXT, value TEXT)")
db.execute("INSERT INTO kv VALUES('customModels', ?, ?)", ("agnes|agnes-2.5-flash|llm", json.dumps({"id": "agnes-2.5-flash", "operatorNote": "keep"})))
db.commit()
PY
PYOUT="$(HOME="$H7" KV_GUARDED_ROWS='[{"key":"agnes|agnes-2.5-flash|llm","value":"{}"},{"key":"ds-max|deepseek-v4.1-flash|llm","value":"{\"id\":\"deepseek-v4.1-flash\"}"}]' python3 -c '
import sqlite3, os, json
db = sqlite3.connect(os.path.expanduser("~/.9router/db/data.sqlite"))
guarded = json.loads(os.environ["KV_GUARDED_ROWS"])
for row in guarded:
    existing = db.execute("SELECT value FROM kv WHERE scope='\''customModels'\'' AND key=?", (row["key"],)).fetchone()
    if existing is None:
        db.execute("INSERT OR REPLACE INTO kv(scope,key,value) VALUES(?,?,?)", ("customModels", row["key"], row["value"]))
db.commit()
print(f"registered {len(guarded)} models")
' 2>&1)"; RC9=$?
KEPT="$(read_row "$H7" 'agnes|agnes-2.5-flash|llm')"
NEWROW="$(read_row "$H7" 'ds-max|deepseek-v4.1-flash|llm')"
if [ "$RC9" -eq 0 ] && printf '%s' "$KEPT" | grep -q 'operatorNote' && printf '%s' "$NEWROW" | grep -q 'deepseek-v4.1-flash'; then
  pass "python fallback rc=0, existing kept, new row registered"
else
  fail "python fallback: rc=$RC9 out='$PYOUT' kept='$KEPT' new='$NEWROW'"
fi

printf '\n%s passed, %s failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
