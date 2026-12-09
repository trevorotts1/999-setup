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

# 3. Helper installed, helper says two -> the count line prints on stderr.
#    No address is exported anywhere: the helper owns the address (its own
#    dotenv stores, then the env). This is the G19 case on the operator Mac.
mkdir -p "$T/home/.claude-nine/skills/shared-utils/cc_owner_questions"
cp "$T/helper/stub.py" "$T/home/.claude-nine/skills/shared-utils/cc_owner_questions/cc_owner_questions.py"
[ -e "$T/marker" ] && rm -f "$T/marker"
run_block
out="$(cat "$T/err")"
[ "$(cat "$T/marker" 2>/dev/null)" = "called" ] && pass "helper installed: helper ran" || bad "helper installed: helper did not run"
printf '%s' "$out" | grep -qx '2 things are waiting on you. Type: what is waiting.' \
  && pass "helper installed: count line prints" || bad "helper installed: line was '$out'"
[ "$(printf '%s' "$out" | grep -c 'things are waiting')" = 1 ] && pass "helper installed: exactly one line" || bad "helper installed: line count"

# 4. G19 (WS23-b) itself: the Mac keeps the helper ONLY in the OpenClaw tree
#    and the Command Center address ONLY in a dotenv store, never exported.
#    The hint must still print. On main the address gate finds nothing and
#    stays silent, so this case fails there.
H2="$T/home-openclaw"
mkdir -p "$H2/.openclaw/skills/shared-utils/cc_owner_questions" "$T/config2"
cp "$T/helper/stub.py" "$H2/.openclaw/skills/shared-utils/cc_owner_questions/cc_owner_questions.py"
rm -f "$T/marker"
HOME="$H2" CLAUDE_CONFIG_DIR="$T/config2" SELF_DIR="$T" STUB_MARKER="$T/marker" \
  bash -c '. "$1"' _ "$T/block.sh" 2>"$T/err4"
out="$(cat "$T/err4")"
[ "$(cat "$T/marker" 2>/dev/null)" = "called" ] \
  && pass "openclaw path only, no exported address: helper ran" \
  || bad "openclaw path only, no exported address: helper did not run"
printf '%s' "$out" | grep -qx '2 things are waiting on you. Type: what is waiting.' \
  && pass "openclaw path only, no exported address: count line prints" \
  || bad "openclaw path only, no exported address: line was '$out'"

# 5. The helper is present but the block is unreachable: an address exported and
#    a helper that fails stays silent, never a stall or a guess.
MISSION_CONTROL_URL="http://cc.invalid" STUB_FAIL=1 run_block 2>/dev/null || true
out="$(cat "$T/err")"
[ -z "$(printf '%s' "$out" | tr -d '[:space:]')" ] && pass "helper fails: no line" || bad "helper fails: printed '$out'"

# 6. No helper anywhere -> no line, no failure, nothing runs.
H3="$T/home-empty"
mkdir -p "$H3" "$T/config3"
rm -f "$T/marker"
HOME="$H3" CLAUDE_CONFIG_DIR="$T/config3" SELF_DIR="$T" STUB_MARKER="$T/marker" \
  bash -c '. "$1"' _ "$T/block.sh" 2>"$T/err6"
out="$(cat "$T/err6")"
[ -z "$(printf '%s' "$out" | tr -d '[:space:]')" ] \
  && pass "no helper anywhere: no line" || bad "no helper anywhere: printed '$out'"
[ ! -e "$T/marker" ] && pass "no helper anywhere: nothing ran" || bad "no helper anywhere: a helper ran"

exit $fail
