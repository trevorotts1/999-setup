#!/usr/bin/env bash
# test-install-role-agents.sh — DEC8 R13 (audit P7#6, status row R13).
#
# The order: short tool lists ("turn on the stuff we wer talking about",
# Trevor Dec 6 ~7:20 PM, control/ORDER-SHORT-TOOLS-20261206.md). The four agent
# files were created, the harness rejected the agentType in that session, and
# then the Dec 7 `rm -rf "$HOME"` wipe destroyed them (LOST-WORK-AUDIT L4).
# This suite proves the four files exist in the repo, carry only the six tools,
# carry NO model pin, and that installer-registration/install-role-agents.sh
# delivers them to both config roots without ever overwriting an owner's file.
#
# Runs in a temp dir; the real HOME is never read or written.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
INST="$HERE/install-role-agents.sh"
ROLES="$HERE/role-agents"
T="$(mktemp -d "${TMPDIR:-/tmp}/role-agents-XXXXXX")" || exit 2
trap 'rm -rf "$T"' EXIT

PASS=0; FAIL=0
pass() { PASS=$((PASS + 1)); printf 'PASS: %s\n' "$1"; }
fail() { FAIL=$((FAIL + 1)); printf 'FAIL: %s\n' "$1"; }

# This suite runs INSIDE a claude-nine session, which exports CLAUDE_CONFIG_DIR
# pointing at the real config root. Every run below must use the fake HOME only.
unset CLAUDE_CONFIG_DIR

# 1. The four files exist with the exact tool list and no model pin.
for role in dec6-builder dec6-checker dec6-fixer dec6-merger; do
  f="$ROLES/$role.md"
  if [ ! -f "$f" ]; then fail "$role.md exists"; continue; fi
  pass "$role.md exists"
  if grep -qx "name: $role" "$f"; then pass "$role: name line"; else fail "$role: name line"; fi
  if grep -qx 'tools: Bash, Read, Edit, Write, Grep, Glob' "$f"; then
    pass "$role: six-tool list exactly"
  else
    fail "$role: six-tool list exactly"
  fi
  if grep -q '^model:' "$f"; then fail "$role: carries NO model pin"; else pass "$role: carries NO model pin"; fi
  if grep -q '^description:' "$f"; then pass "$role: has a description"; else fail "$role: has a description"; fi
done
# Negative control: a wrong tool list must be caught by the same grep.
printf -- '---\nname: x\ntools: Bash, Read, Agent\n---\n' >"$T/wrong.md"
grep -qx 'tools: Bash, Read, Edit, Write, Grep, Glob' "$T/wrong.md" \
  && fail "control: a wrong tool list is not accepted" \
  || pass "control: a wrong tool list is not accepted"

# 2. --check writes nothing.
mkdir -p "$T/h1/.claude" "$T/h1/.claude-nine"
before="$(find "$T/h1" | sort)"
HOME="$T/h1" bash "$INST" --check >/dev/null 2>&1
[ "$(find "$T/h1" | sort)" = "$before" ] && pass "--check writes nothing" || fail "--check writes nothing"

# 3. A clean install lands all four in BOTH roots.
HOME="$T/h1" bash "$INST" >"$T/out1" 2>&1; rc=$?
[ "$rc" -eq 0 ] && pass "clean install exits 0" || fail "clean install exits 0 (rc=$rc)"
for r in .claude .claude-nine; do
  n="$(ls "$T/h1/$r/agents"/dec6-*.md 2>/dev/null | wc -l | tr -d ' ')"
  [ "$n" = 4 ] && pass "all four land in $r" || fail "all four land in $r (found $n)"
done
cmp -s "$ROLES/dec6-builder.md" "$T/h1/.claude/agents/dec6-builder.md" \
  && pass "installed bytes equal the shipped bytes" || fail "installed bytes equal the shipped bytes"

# 4. A second run is a no-op.
HOME="$T/h1" bash "$INST" >"$T/out2" 2>&1; rc=$?
[ "$rc" -eq 0 ] && pass "second run exits 0" || fail "second run exits 0 (rc=$rc)"
[ "$(grep -c '^OK ' "$T/out2")" = 8 ] && pass "second run: eight OK, nothing written" \
  || fail "second run: eight OK, nothing written ($(grep -c '^OK ' "$T/out2"))"

# 5. An owner's edited file is KEPT, never overwritten.
printf 'my own checker\n' >"$T/h1/.claude/agents/dec6-checker.md"
HOME="$T/h1" bash "$INST" >"$T/out3" 2>&1; rc=$?
[ "$(cat "$T/h1/.claude/agents/dec6-checker.md")" = "my own checker" ] \
  && pass "owner's file is not overwritten" || fail "owner's file is not overwritten"
[ "$rc" -eq 4 ] && pass "exit 4 names the kept file" || fail "exit 4 names the kept file (rc=$rc)"

# 6. A symlinked destination is never written through.
#    Windows' Git Bash cannot create a symlink without developer mode, so the
#    case is SKIPPED there rather than failed — and the skip is printed, never
#    silent.
rm -f "$T/h1/.claude/agents/dec6-builder.md"
printf 'target\n' >"$T/outside.md"
if ln -s "$T/outside.md" "$T/h1/.claude/agents/dec6-builder.md" 2>/dev/null \
   && [ -L "$T/h1/.claude/agents/dec6-builder.md" ]; then
  HOME="$T/h1" bash "$INST" >"$T/out4" 2>&1; rc=$?
  [ "$(cat "$T/outside.md")" = "target" ] && pass "symlink target untouched" || fail "symlink target untouched"
  grep -q 'BLOCKED .*dec6-builder.md (a foreign symlink' "$T/out4" \
    && pass "symlink reported BLOCKED" || fail "symlink reported BLOCKED"
else
  printf 'SKIP: symlink case (this platform cannot create symlinks)\n'
fi

# 7. Single root via --root: nothing outside it is created.
HOME="$T/h2" bash "$INST" --root "$T/h2/one" >"$T/out5" 2>&1
[ -f "$T/h2/one/agents/dec6-merger.md" ] && pass "--root installs there" || fail "--root installs there"
[ ! -e "$T/h2/.claude" ] && pass "--root touches no default root" || fail "--root touches no default root"

# 8. CLAUDE_CONFIG_DIR selects a single root (Windows single-root shape).
mkdir -p "$T/h3/cfg"
HOME="$T/h3" CLAUDE_CONFIG_DIR="$T/h3/cfg" bash "$INST" >/dev/null 2>&1
[ -f "$T/h3/cfg/agents/dec6-builder.md" ] && pass "CLAUDE_CONFIG_DIR root used" || fail "CLAUDE_CONFIG_DIR root used"
[ ! -e "$T/h3/.claude" ] && pass "CLAUDE_CONFIG_DIR: no other root created" || fail "CLAUDE_CONFIG_DIR: no other root created"

printf 'RESULT %s PASS %s FAIL\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
