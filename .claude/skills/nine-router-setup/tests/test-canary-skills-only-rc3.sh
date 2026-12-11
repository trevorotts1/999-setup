#!/usr/bin/env bash
# test-canary-skills-only-rc3.sh — canary N2 regression.
# Plain `--skills-only` APPLY on a healthy Mac exited 3 forever when a
# skill-level symlink pointed at an OLDER tree (installed stamp < bundle
# stamp): content not delivered, nothing written, every roll red. APPLY now
# mirrors bundle_adapter's "relink" case for that one shape: unlink the link
# only, materialise the bundle tree, old target untouched, exit 0. CHECK
# reports WOULD REPAIR and stays read-only (rc 3). Equal/newer/unreadable/
# unstamped destinations keep the STALE rc=3 behaviour.
# Fake HOME + fake bundle (the test-skills-only.sh pattern); real home untouched.
set -uo pipefail
SCRIPT="$(cd "$(dirname "$0")/.." && pwd)/scripts/setup-macos.sh"
BUNDLE="$(cd "$(dirname "$SCRIPT")/../.." && pwd)"
if [ "$(uname -s)" != "Darwin" ] || [ "$(uname -m)" != "arm64" ]; then
  echo "SKIP: setup-macos.sh is macOS arm64 only"; exit 0
fi
ROOT="$(mktemp -d)"; trap 'rm -rf "$ROOT"' EXIT
PASS=0; FAIL=0
pass() { PASS=$((PASS + 1)); printf 'PASS: %s\n' "$1"; }
fail() { FAIL=$((FAIL + 1)); printf 'FAIL: %s\n' "$1"; }

# python3 that imports jsonschema without user site (skills-only APPLY probes it).
# On boxes where jsonschema lives only in ~/.claude/pydeps (the installer's own
# folder), point OC_PYDEPS_DIR at it read-only instead of pip-installing.
PYJS=""
for c in "$(command -v python3 2>/dev/null)" /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  [ -n "$c" ] && [ -x "$c" ] && HOME="$ROOT" PYTHONNOUSERSITE=1 "$c" -B -c 'import jsonschema' >/dev/null 2>&1 && { PYJS="$c"; break; }
done
if [ -z "$PYJS" ]; then
  for d in "$HOME/.claude/pydeps"/py*/; do
    [ -d "${d}jsonschema" ] || continue
    OC_PYDEPS_DIR="${d%/}"; : "${OC_PYDEPS_DIR}"
    HOME="$ROOT" PYTHONNOUSERSITE=1 "$(command -v python3)" -B -c "import sys; sys.path.insert(0, sys.argv[1]); import jsonschema" "$OC_PYDEPS_DIR" >/dev/null 2>&1 && { PYJS="$(command -v python3)"; break; }
  done
fi
[ -n "$PYJS" ] || { echo "PRECONDITION: no python3 importing jsonschema (system or pydeps)"; exit 2; }
export OC_PYDEPS_DIR="${OC_PYDEPS_DIR:-}"
SHIMS="$ROOT/shims"; mkdir -p "$SHIMS"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$PYJS" > "$SHIMS/python3"; chmod +x "$SHIMS/python3"

# Fake bundle: manifest names exactly eli5; bundle stamp 2.0.0.
FE="$ROOT/fake"
mkdir -p "$FE/.claude/skills/nine-router-setup/scripts/common" "$FE/.claude/skills/eli5" "$FE/CONTROL"
ln -s "$(dirname "$SCRIPT")/common" "$FE/.claude/skills/nine-router-setup/scripts/common-link" 2>/dev/null || true
cp "$(dirname "$SCRIPT")/common/settings-lock.sh" "$FE/.claude/skills/nine-router-setup/scripts/common/settings-lock.sh"
cp -R "$BUNDLE/eli5/." "$FE/.claude/skills/eli5/"
printf '2.0.0\n' > "$FE/.claude/skills/eli5/VERSION"
printf 'eli5\n' > "$FE/CONTROL/bundled-skills.txt"
FAKE_SCRIPTS="$FE/.claude/skills/nine-router-setup/scripts"

run() { OUT="$(env -u CLAUDE_CONFIG_DIR HOME="$1" NINEROUTER_PORT=1 NINE_SETUP_SCRIPT_DIR="$FAKE_SCRIPTS" PATH="$SHIMS:/usr/bin:/bin:/usr/sbin:/sbin" bash "$SCRIPT" "${@:2}" 2>&1)"; RC=$?; }
okbox() { mkdir -p "$1/.9router" "$1/.local/bin" "$1/.claude/skills"; echo CANARY > "$1/.9router/db.json"; echo CANARY > "$1/.local/bin/claude-nine"; }

# case A: older-stamp stale symlink -> APPLY repairs (link only), exit 0
HA="$ROOT/ha"; okbox "$HA"
mkdir -p "$ROOT/old-eli5"; echo 'old eli5 content' > "$ROOT/old-eli5/SKILL.md"; printf '1.0.0\n' > "$ROOT/old-eli5/VERSION"
ln -s "$ROOT/old-eli5" "$HA/.claude/skills/eli5"
run "$HA" --skills-only --check
[ "$RC" -eq 3 ] && [ -L "$HA/.claude/skills/eli5" ] && pass "check: older-stamp stale link reports WOULD REPAIR, rc 3, read-only" || fail "check older-stamp: rc=$RC link=$(test -L "$HA/.claude/skills/eli5" && echo link)"
case "$OUT" in *"WOULD REPAIR eli5"*"installed 1.0.0 < bundle 2.0.0"*) pass "check: WOULD REPAIR names both stamps";; *) fail "check: WOULD REPAIR line wrong";; esac
run "$HA" --skills-only
[ "$RC" -eq 0 ] && pass "apply: older-stamp stale link repaired, exit 0 (canary N2)" || fail "apply older-stamp: rc=$RC"
[ -d "$HA/.claude/skills/eli5" ] && [ ! -L "$HA/.claude/skills/eli5" ] && cmp -s "$FE/.claude/skills/eli5/SKILL.md" "$HA/.claude/skills/eli5/SKILL.md" && pass "apply: destination is a real dir with bundle content" || fail "apply: bundle content not materialised"
[ "$(cat "$ROOT/old-eli5/SKILL.md")" = "old eli5 content" ] && pass "apply: old target untouched" || fail "apply: old target touched"
case "$OUT" in *"REPAIRED eli5"*"installed 1.0.0 < bundle 2.0.0"*) pass "apply: REPAIRED line names stamps";; *) fail "apply: REPAIRED line missing";; esac
run "$HA" --skills-only
[ "$RC" -eq 0 ] && pass "apply: second run idempotent, exit 0" || fail "apply idempotent: rc=$RC"

# case B: equal stamp differing tree -> still STALE rc 3 (not auto-repaired)
HB="$ROOT/hb"; okbox "$HB"
mkdir -p "$ROOT/eq-eli5"; echo 'different eli5' > "$ROOT/eq-eli5/SKILL.md"; printf '2.0.0\n' > "$ROOT/eq-eli5/VERSION"
ln -s "$ROOT/eq-eli5" "$HB/.claude/skills/eli5"
run "$HB" --skills-only
[ "$RC" -eq 3 ] && [ -L "$HB/.claude/skills/eli5" ] && pass "apply: equal-stamp differing tree stays STALE rc 3, link untouched" || fail "equal stamp: rc=$RC"

# case C: newer dest stamp -> still STALE rc 3 (never downgrade a newer install)
HC="$ROOT/hc"; okbox "$HC"
mkdir -p "$ROOT/new-eli5"; echo 'newer eli5' > "$ROOT/new-eli5/SKILL.md"; printf '3.0.0\n' > "$ROOT/new-eli5/VERSION"
ln -s "$ROOT/new-eli5" "$HC/.claude/skills/eli5"
run "$HC" --skills-only
[ "$RC" -eq 3 ] && [ -L "$HC/.claude/skills/eli5" ] && pass "apply: newer-stamp tree stays STALE rc 3" || fail "newer stamp: rc=$RC"

# case D: unstamped dest tree -> still STALE rc 3 (no stamp, no auto-repair)
HD="$ROOT/hd"; okbox "$HD"
mkdir -p "$ROOT/nostamp-eli5"; echo 'unstamped eli5' > "$ROOT/nostamp-eli5/SKILL.md"
ln -s "$ROOT/nostamp-eli5" "$HD/.claude/skills/eli5"
run "$HD" --skills-only
[ "$RC" -eq 3 ] && [ -L "$HD/.claude/skills/eli5" ] && pass "apply: unstamped tree stays STALE rc 3" || fail "unstamped: rc=$RC"

printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
