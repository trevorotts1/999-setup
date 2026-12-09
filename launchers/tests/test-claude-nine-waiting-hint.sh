#!/bin/bash
# E12: the claude-nine start line says what is waiting on the owner.
# Launcher simulation: the production hint block is extracted from
# launchers/macos/claude-nine and run in a fake HOME against a stub helper,
# so nothing real is touched and no network is used.
#   with an address set and two waiting -> the count line prints
#   with no address set                 -> no line, and the helper never runs
set -uo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LAUNCHER="$REPO/launchers/macos/claude-nine"
T="$(mktemp -d "${TMPDIR:-/tmp}/e12-waiting-XXXXXX")" || exit 1
trap 'rm -rf "$T"' EXIT
fail=0
pass() { echo "PASS $1"; }
bad() { echo "FAIL $1"; fail=1; }

# 1. The launcher carries the block and calls it before the start line.
grep -q '^# >>> cc-waiting-hint' "$LAUNCHER" \
  && grep -q '^cc_waiting_hint$' "$LAUNCHER" \
  && ok=1 || ok=0
[ "$ok" = 1 ] && pass "launcher carries the hint block and calls it" || bad "hint block or call missing"
awk '/^# >>> cc-waiting-hint/{s=NR} /^# <<< cc-waiting-hint/{e=NR; exit} END{exit !(s && e && s < e)}' "$LAUNCHER" \
  && pass "hint block boundaries are ordered" || bad "hint block markers"

# 2. Extract the production block verbatim and source it in a fake HOME.
sed -n '/^# >>> cc-waiting-hint/,/^# <<< cc-waiting-hint/p' "$LAUNCHER" >"$T/block.sh"
grep -q 'cc_waiting_hint()' "$T/block.sh" && pass "block defines cc_waiting_hint" || bad "block has no function"

mkdir -p "$T/home" "$T/helper"
cat >"$T/helper/stub.py" <<'STUB'
import json, os, sys
open(os.environ["STUB_MARKER"], "w").write("called")
if os.environ.get("STUB_FAIL") == "1":
    raise SystemExit(3)
print(json.dumps({"count": 2, "items": [
    {"code": "Q-AAA111", "title": "one"}, {"code": "Q-BBB222", "title": "two"}]}))
STUB

run_block() { # extra env assignments already exported by caller
  HOME="$T/home" CLAUDE_CONFIG_DIR="$T/home/.claude-nine" SELF_DIR="$T" \
    STUB_MARKER="$T/marker" bash -c '. "$1"' _ "$T/block.sh" 2>"$T/err"
}

# 3. Address set, helper says two -> the count line prints on stderr.
mkdir -p "$T/home/.claude-nine/skills/shared-utils/cc_owner_questions"
cp "$T/helper/stub.py" "$T/home/.claude-nine/skills/shared-utils/cc_owner_questions/cc_owner_questions.py"
[ -e "$T/marker" ] && rm -f "$T/marker"
MISSION_CONTROL_URL="http://cc.invalid" run_block
out="$(cat "$T/err")"
[ "$(cat "$T/marker" 2>/dev/null)" = "called" ] && pass "address set: helper ran" || bad "address set: helper did not run"
printf '%s' "$out" | grep -qx '2 things are waiting on you. Type: what is waiting.' \
  && pass "address set: count line prints" || bad "address set: line was '$out'"
[ "$(printf '%s' "$out" | grep -c 'things are waiting')" = 1 ] && pass "address set: exactly one line" || bad "address set: line count"

# 4. No address set -> no line and the helper is never invoked (so no network).
rm -f "$T/marker"
MISSION_CONTROL_URL="" MC_ROUTE_INGEST_URL="" CC_OWNER_QUESTIONS_URL="" run_block
out="$(cat "$T/err")"
[ -z "$(printf '%s' "$out" | tr -d '[:space:]')" ] && pass "no address: no line" || bad "no address: printed '$out'"
[ ! -e "$T/marker" ] && pass "no address: helper never ran (no network call)" || bad "no address: helper ran"

# 5. Address set but the helper cannot answer -> silent, never a stall or a guess.
MISSION_CONTROL_URL="http://cc.invalid" STUB_FAIL=1 run_block 2>/dev/null || true
out="$(cat "$T/err")"
[ -z "$(printf '%s' "$out" | tr -d '[:space:]')" ] && pass "helper fails: no line" || bad "helper fails: printed '$out'"

# 6. Helper missing on a box with an address -> no line, no failure.
rm -rf "$T/home/.claude-nine/skills"
MISSION_CONTROL_URL="http://cc.invalid" run_block
out="$(cat "$T/err")"
[ -z "$(printf '%s' "$out" | tr -d '[:space:]')" ] && pass "helper missing: no line" || bad "helper missing: printed '$out'"

# 7. G19 (WS23-b): the cluster box keeps the helper ONLY in the OpenClaw tree,
#    which 999's launcher never filled before. The hint must also look in
#    ~/.openclaw/skills/shared-utils/cc_owner_questions/ and print the count.
#    On main that path is not searched, so this case prints nothing and fails.
H2="$T/home-openclaw"
mkdir -p "$H2/.openclaw/skills/shared-utils/cc_owner_questions" "$T/config2"
cp "$T/helper/stub.py" "$H2/.openclaw/skills/shared-utils/cc_owner_questions/cc_owner_questions.py"
rm -f "$T/marker"
HOME="$H2" CLAUDE_CONFIG_DIR="$T/config2" SELF_DIR="$T" STUB_MARKER="$T/marker" \
  MISSION_CONTROL_URL="http://cc.invalid" bash -c '. "$1"' _ "$T/block.sh" 2>"$T/err7"
out="$(cat "$T/err7")"
[ "$(cat "$T/marker" 2>/dev/null)" = "called" ] \
  && pass "openclaw path only: helper ran" || bad "openclaw path only: helper did not run"
printf '%s' "$out" | grep -qx '2 things are waiting on you. Type: what is waiting.' \
  && pass "openclaw path only: count line prints" || bad "openclaw path only: line was '$out'"

# 8. OpenClaw path absent too -> still silent (no line, no helper run).
H3="$T/home-empty"
mkdir -p "$H3" "$T/config3"
rm -f "$T/marker"
HOME="$H3" CLAUDE_CONFIG_DIR="$T/config3" SELF_DIR="$T" STUB_MARKER="$T/marker" \
  MISSION_CONTROL_URL="http://cc.invalid" bash -c '. "$1"' _ "$T/block.sh" 2>"$T/err8"
out="$(cat "$T/err8")"
[ -z "$(printf '%s' "$out" | tr -d '[:space:]')" ] \
  && pass "no helper anywhere: no line" || bad "no helper anywhere: printed '$out'"
[ ! -e "$T/marker" ] && pass "no helper anywhere: nothing ran" || bad "no helper anywhere: a helper ran"

exit $fail
