#!/usr/bin/env bash
# Regression (BFX-011 / C14): `install-9router-guards.sh --upgrade` must print ONE machine line
#     9ROUTER-RESULT rc=<exit code> from=<version before> to=<version installed at exit>
# as the very last line of EVERY --upgrade run, whatever the exit code, so the Big Fleet Roll tool reads the
# verdict from the line instead of parsing `npm ls`. The reader regex (BFX-013) is
#     ^9ROUTER-RESULT rc=([0-9]+) from=(\S*) to=(\S*)$
# and the line must match it byte for byte (exactly one such line, last, LF-terminated, on stdout, nothing after).
# Exit codes keep their meaning: 0 verified, 2 tooling/usage, 3 rolled back and proven, 4 rollback incomplete
# (1 = a patched file does not parse; it is not part of the reader's map but still carries the line).
# Also covers the rollback that survives its own router restart: NR_GUARDS_ROOT, the failed probe's reply in the log, and the
# rollback result written before the restart (parts 12 to 14); and the one restart of a run, after its last guard (part 15).
# Offline: fake npm / curl / claude-nine / launchctl / ps in a scratch HOME and a scratch PATH, a fake 9Router bundle, a STUB guard.
# The installer is run as a byte-identical COPY beside the stub guard (its assets dir derives from its own
# location), so no real guard can touch a live 9Router and no routed request is ever sent.
# Usage: test-9router-result-line.sh   (INSTALLER=path overrides the script under test,
#                                       BASH_UNDER_TEST=/path/to/bash pins the interpreter)
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
I_REAL="${INSTALLER:-$HERE/../scripts/macos/install-9router-guards.sh}"
BASH_UNDER_TEST="${BASH_UNDER_TEST:-bash}"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; mkdir -p "$HOME"
unset CLAUDE_CONFIG_DIR NR_GUARDS_ROOT NINEROUTER_NO_RESTART   # keep the fake HOME (and the roots named below) authoritative
NODE_OK=0; for n in /opt/homebrew/bin/node /usr/local/bin/node "$(command -v node || true)"; do [ -x "$n" ] && NODE_OK=1; done
[ "$NODE_OK" = 1 ] || { echo "SKIP: no node on this box"; exit 0; }
command -v python3 >/dev/null 2>&1 || { echo "SKIP: no python3 on this box"; exit 0; }

SK="$T/skill"; mkdir -p "$SK/scripts/macos" "$SK/assets/guards/patches/noop"
cp "$I_REAL" "$SK/scripts/macos/install-9router-guards.sh"
# The stub guard logs what it sees of NR_GUARDS_ROOT; ROUTER_BOOTS_MID_RUN=1 = something else (a watchdog) restarts the router meanwhile.
cat > "$SK/assets/guards/9router-nextserver-guard.sh" <<'GUARD'
#!/bin/sh
echo "nextserver root=$1 env=${NR_GUARDS_ROOT-unset}" >> "$GUARD_LOG"
[ -z "${ROUTER_BOOTS_MID_RUN:-}" ] || : > "$BOOTING"
exit 0
GUARD
# Stand-in for opencode-toolargs: puts its six markers in a chunk of their own unless they are there already, then runs the REAL
# guard's own restart lines, copied from it here. Only its question "is a router up on port 20128?" is answered yes instead of asked.
RESTART_LINES="$(sed -n '/^if .*NINEROUTER_NO_RESTART/,/^fi$/p' "$HERE/../assets/guards/9router-opencode-toolargs-guard.sh" | sed 's#/usr/bin/nc -z 127\.0\.0\.1 20128#true#')"
case "$RESTART_LINES" in *"nc -z"*) RESTART_LINES="" ;; *"&& true "*"launchctl kickstart"*) ;; *) RESTART_LINES="" ;; esac
[ -n "$RESTART_LINES" ] || { echo "FAIL: the restart lines of the real opencode-toolargs guard were not found (changed there? follow it here)"; exit 1; }
{ cat <<'GUARD'
#!/usr/bin/env bash
ROOT="$1"; say() { :; }; _resolve_9router_root() { echo "$ROOT"; }
echo "opencode-toolargs" >> "$GUARD_LOG"
c="$ROOT/app/.next-cli-build/server/chunks/toolargs.js"; [ ! -e "$c" ] || exit 0
for m in toolargs-recovery-v1 failover-guard-v2 ollama-overload-guard-v1 ollama-nonstream-claude-v1 ollama-stream-error-v1 tool-id-sanitize-v1; do
  echo "/*$m*/"; done > "$c"
GUARD
printf '%s\nexit 0\n' "$RESTART_LINES"; } > "$SK/assets/guards/9router-opencode-toolargs-guard.sh"
chmod +x "$SK/assets/guards/"*.sh
printf 'x\n' > "$SK/assets/guards/patches/noop/noop.txt"
I="$SK/scripts/macos/install-9router-guards.sh"

# Scratch PATH first: a fake claude-nine (the real one would send a paid routed request) and a fake curl (health).
mkdir -p "$T/bin"
cat > "$T/bin/claude-nine" <<'NINE'
#!/bin/sh
printf '%b' "${PROBE_OUT-routing works\n}"
[ -z "${PROBE_HANG:-}" ] || exec sleep 60
exit "${PROBE_RC:-0}"
NINE
printf '#!/bin/sh\nexit 0\n' > "$T/bin/curl"
chmod +x "$T/bin/claude-nine" "$T/bin/curl"
export PATH="$T/bin:$PATH"

# Fake npm. FAKE_MODE=real   -> installs the asked version at <prefix>/lib/node_modules/9router
#           FAKE_MODE=noop   -> exits 0 and changes nothing
#           FAKE_MODE=other  -> installs 0.5.150 whatever was asked, except the rollback pin 0.5.100 (rollback works)
#           FAKE_MODE=failrb -> installs 0.5.150 whatever was asked, and FAILS the rollback pin (rollback impossible)
cat > "$T/npm" <<'NPM'
#!/usr/bin/env bash
[ "$1" = view ] && { echo 0.5.200; exit 0; }
[ "$1" = install ] || exit 0
while [ $# -gt 0 ]; do case "$1" in --prefix) P="$2"; shift ;; 9router@*) V="${1#9router@}" ;; esac; shift; done
[ "$V" = latest ] && V=0.5.200
[ "$FAKE_MODE" = noop ] && exit 0
if [ "$FAKE_MODE" = failrb ] && [ "$V" = 0.5.100 ]; then exit 1; fi
{ [ "$FAKE_MODE" = other ] || [ "$FAKE_MODE" = failrb ]; } && [ "$V" != 0.5.100 ] && V=0.5.150
D="$P/lib/node_modules/9router"
mkdir -p "$D"; printf '{"name": "9router", "version": "%s"}\n' "$V" > "$D/package.json"
rm -f "$D/app/.next-cli-build/server/chunks/toolargs.js"   # a fresh package carries no patch
NPM
chmod +x "$T/npm"; export NINEROUTER_NPM="$T/npm"

# Fake launchctl. `print` answers only when FAKE_CLI is set (the job then runs that cli.js). `kickstart` is logged, copies the log as it is
# at that moment to out.at-kickstart and starts the "router": 9Router's own startup rule (cli.js killAllAppProcesses), kill -9 on
# every process whose command line holds "node" and "/9router". Here it is applied ONLY to processes this test started, walked
# down from the test's own pid (itself excluded), never to a system-wide match. A router is still starting for a moment after its
# restart, so the rule is applied once more at the next `print` (the file $BOOTING).
cat > "$T/launchctl" <<'LC'
#!/usr/bin/env bash
router_starts() {
  local all kids="$TEST_PID" p c; all="$(ps -axo pid=,ppid=)"
  while :; do
    kids="$(printf '%s\n' "$all" | awk -v up=" $kids " 'index(up, " " $2 " ") { printf "%s ", $1 }')"
    [ -n "$kids" ] || return 0
    for p in $kids; do
      c="$(ps -ww -o command= -p "$p" 2>/dev/null | tr 'A-Z' 'a-z')"
      case "$c" in *node*) case "$c" in */9router*) echo "$c" >> "$KILLED"; kill -9 "$p" ;; esac ;; esac
    done
  done
}
[ -n "${FAKE_CLI:-}" ] || exit 113
case "$1" in
  print) if [ -e "$BOOTING" ]; then rm -f "$BOOTING"; router_starts; fi
         printf 'x = {\n\targuments = {\n\t\t/usr/bin/node\n\t\t%s\n\t}\n}\n' "$FAKE_CLI" ;;
  kickstart) echo kickstart >> "$GUARD_LOG"; cp "$OUT" "$OUT.at-kickstart"; : > "$BOOTING"; router_starts ;;
esac
exit 0
LC
printf '#!/bin/sh\nexit 0\n' > "$T/ps"; chmod +x "$T/launchctl" "$T/ps"
ln -s "$T/launchctl" "$T/bin/launchctl"   # the guards call plain `launchctl`: it must never be the real one
[ "$(command -v launchctl)" = "$T/bin/launchctl" ] || { echo "FAIL: launchctl is not the fake one"; exit 1; }
export NINEROUTER_LAUNCHCTL="$T/launchctl" NINEROUTER_PS="$T/ps" NINEROUTER_LAUNCHD_DIR="$T/no-launchd" NINEROUTER_PORT=1
export NINEROUTER_BIN_DIR="$T/guards-bin" NINEROUTER_PATCH_DIR="$T/patches"
export TEST_PID=$$ OUT="$T/out" BOOTING="$T/booting" KILLED="$T/killed" GUARD_LOG="$T/guard.log"

# Fake bundle at <prefix>/lib/node_modules/9router, version 0.5.100. $2 = "bad" makes a chunk that does not parse;
# $3 = "nomarker" leaves the nextserver patch marker out (rollback re-proof then fails).
mkroot() {
  local d="$1/lib/node_modules/9router"; local c="$d/app/.next-cli-build/server/chunks"
  mkdir -p "$c" "$d/app/.next-cli-build/server/app/api/usage/stream"
  printf '{"name": "9router", "version": "0.5.100"}\n' > "$d/package.json"
  if [ "${2:-}" = bad ]; then printf 'var a=;\n' > "$c/a.js"; else printf 'var a=1;\n' > "$c/a.js"; fi
  if [ "${3:-}" = nomarker ]; then printf 'var b=2;\n' > "$d/cli.js"
  else printf '/*__r9OwnNextServerPids __r9OwnNextServerPids*/var b=2;\n' > "$d/cli.js"; fi
  printf '%s\n' "$d"
}

reset() { rm -f "$OUT.at-kickstart" "$BOOTING"; : > "$KILLED"; : > "$GUARD_LOG"; }   # the fakes' records of the last run
fail() { echo "FAIL: $1"; [ -f "$T/out" ] && sed 's/^/    | /' "$T/out"; exit 1; }

# run <label> <expected rc> <expected from> <expected to> <installer args...>
# Merged stdout+stderr go to one file: the strictest reading of "last line".
check() {
  local label="$1" erc="$2" efrom="$3" eto="$4"; shift 4
  reset
  "$BASH_UNDER_TEST" "$I" "$@" >"$T/out" 2>&1; local rc=$?
  [ "$rc" = "$erc" ] || fail "$label: exit $rc, want $erc"
  python3 -I - "$T/out" "$erc" "$efrom" "$eto" <<'PY' || fail "$label: result line wrong"
import re, sys
raw = open(sys.argv[1], "rb").read()
erc, efrom, eto = sys.argv[2:5]
lines = raw.split(b"\n")
assert raw.endswith(b"\n"), "output does not end with a newline"
assert lines[-1] == b"", "unexpected trailing bytes"
last = lines[-2].decode("utf-8", "replace")
m = re.fullmatch(r"9ROUTER-RESULT rc=([0-9]+) from=(\S*) to=(\S*)", last)
assert m, "last line is not the result line: %r" % last
assert sum(1 for l in lines if l.startswith(b"9ROUTER-RESULT")) == 1, "result line is not unique"
assert m.groups() == (erc, efrom, eto), "got %r want %r" % (m.groups(), (erc, efrom, eto))
PY
}

# 1. exit 0: patches proven, health answers, routed request answers.
R="$(mkroot "$T/p1")"
FAKE_MODE=real check "success" 0 0.5.100 0.5.104 --no-restart --root "$R" --upgrade 0.5.104 nextserver
grep -q 'upgrade verified' "$T/out" || fail "success: upgrade not verified (wrong path taken)"

# 2. exit 2: npm "succeeds" but ROOT is untouched.
R="$(mkroot "$T/p2")"
FAKE_MODE=noop check "npm no-op" 2 0.5.100 0.5.100 --no-restart --root "$R" --upgrade 0.5.104 nextserver

# 2b. stdout-only reader: the line is on stdout, never on stderr, and is the last stdout line.
FAKE_MODE=noop "$BASH_UNDER_TEST" "$I" --no-restart --root "$R" --upgrade 0.5.104 nextserver >"$T/so" 2>"$T/se"
tail -n 1 "$T/so" | grep -qx '9ROUTER-RESULT rc=2 from=0.5.100 to=0.5.100' || fail "stdout-only: last stdout line is not the result line"
grep -q 'ROUTER-RESULT' "$T/se" && fail "stdout-only: result line leaked to stderr"

# 3. exit 2: a version range is refused before anything is installed.
R="$(mkroot "$T/p3")"
FAKE_MODE=real check "version range refused" 2 0.5.100 0.5.100 --no-restart --root "$R" --upgrade '^0.5' nextserver

# 4. exit 2: ROOT outside any node_modules (prefix cannot be derived) - from falls back to the live version.
mkdir -p "$T/odd"; cp -R "$T/p3/lib/node_modules/9router" "$T/odd/9router"
FAKE_MODE=real check "odd root refused" 2 0.5.100 0.5.100 --no-restart --root "$T/odd/9router" --upgrade 0.5.104 nextserver

# 5. exit 2 before any package exists (usage error): both sides empty, the line is still there.
FAKE_MODE=real check "usage error" 2 "" "" --bogus --upgrade
FAKE_MODE=real check "no package" 2 "" "" --no-restart --root "$T/does-not-exist" --upgrade

# 6. exit 3: landed on a version nobody asked for, rolled back, patches re-proven.
R="$(mkroot "$T/p6")"
FAKE_MODE=other check "rolled back" 3 0.5.100 0.5.100 --no-restart --root "$R" --upgrade 0.5.104 nextserver
grep -q 'rollback OK' "$T/out" || fail "rolled back: not the proven-rollback path"

# 7. exit 4, rollback reinstalled the old version but the patches are not proven: to is the version on disk.
R="$(mkroot "$T/p7" ok nomarker)"
FAKE_MODE=other check "rollback unproven" 4 0.5.100 0.5.100 --no-restart --root "$R" --upgrade 0.5.104 nextserver
grep -q 'ROLLBACK INCOMPLETE' "$T/out" || fail "rollback unproven: wrong path"

# 8. exit 4, rollback impossible: the box stays on the wrong version and the line says so (from != to).
R="$(mkroot "$T/p8")"
FAKE_MODE=failrb check "rollback failed" 4 0.5.100 0.5.150 --no-restart --root "$R" --upgrade 0.5.104 nextserver
grep -q 'ROLLBACK FAILED' "$T/out" || fail "rollback failed: wrong path"

# 9. exit 1: upgraded, but a patched file does not parse (no rollback on this path).
R="$(mkroot "$T/p9" bad)"
FAKE_MODE=real check "syntax fail" 1 0.5.100 0.5.104 --no-restart --root "$R" --upgrade 0.5.104 nextserver
grep -q 'SYNTAX FAIL' "$T/out" || fail "syntax fail: wrong path"

# 10. --help with --upgrade still ends on the line (exit 0); a version never read stays empty-safe.
FAKE_MODE=real check "help" 0 "" "" --help --upgrade

# 11. NO line without --upgrade (--check run and a plain usage error).
R="$(mkroot "$T/p11")"
"$BASH_UNDER_TEST" "$I" --check --no-restart --root "$R" nextserver >"$T/out" 2>&1
grep -q '9ROUTER-RESULT' "$T/out" && fail "--check without --upgrade printed a result line"
"$BASH_UNDER_TEST" "$I" --bogus >"$T/out" 2>&1
grep -q '9ROUTER-RESULT' "$T/out" && fail "usage error without --upgrade printed a result line"

# has <text> / hasnt <text>: a literal text in the log of the last run. before <a> <b>: a's line comes before b's.
has() { grep -qF -- "$1" "$T/out" || fail "$label: not in the log: $1"; }
hasnt() { grep -qF -- "$1" "$T/out" && fail "$label: must not be in the log: $1"; return 0; }
before() { [ "$(grep -nF -- "$1" "$T/out" | head -1 | cut -d: -f1)" -lt "$(grep -nF -- "$2" "$T/out" | head -1 | cut -d: -f1)" ] || fail "$label: '$1' is not before '$2'"; }

# 12. NR_GUARDS_ROOT: the rollback survives the router it restarts.
# 12a. The upgrade fails its probe, a watchdog restarts the router during the re-apply (it starts while the script runs its own
#      internal --check), and the rollback restarts it again. Neither start finds "/9router" on the script's command lines.
label="rollback survives the restart"; R="$(mkroot "$T/p12")"
NR_GUARDS_ROOT="$R" FAKE_CLI="$R/cli.js" ROUTER_BOOTS_MID_RUN=1 FAKE_MODE=real PROBE_OUT="no" \
  check "$label" 3 0.5.100 0.5.100 --upgrade 0.5.104 nextserver
has 'rollback OK'; [ -e "$T/out.at-kickstart" ] || fail "$label: the router was never restarted"
[ ! -s "$KILLED" ] || fail "$label: the starting router killed: $(cat "$KILLED")"
# 12b. The variable stops at the script: the guards still get the root as their argument and never see the variable.
saw="$(grep root= "$GUARD_LOG" | sort -u)"; [ "$saw" = "nextserver root=$R env=unset" ] || fail "$label: a guard saw: $saw"
# 12c. Control: with --root the same rule does kill the script (137), so 12a is a real survival. The verdict is already in the log.
label="control: --root is killed"; R="$(mkroot "$T/p12c")"; reset
{ FAKE_CLI="$R/cli.js" FAKE_MODE=real PROBE_OUT="no" "$BASH_UNDER_TEST" "$I" --root "$R" --upgrade 0.5.104 nextserver >"$T/out" 2>&1; rc=$?; } 2>/dev/null
[ "$rc" = 137 ] || fail "$label: exit $rc, want 137 (the fake router's rule does not bite)"
has 'rollback OK'
# 12d. Same checks as --root: a prefix is accepted, --root wins, empty (either one) = not set, any other folder is exit 2.
A="$(mkroot "$T/pA")"; B="$(mkroot "$T/pB")"
at() { "$BASH_UNDER_TEST" "$I" --check --no-restart "$@" >"$T/out" 2>&1; sed -n 's/^\[guards\] 9Router 0\.5\.100 at //p' "$T/out"; }
label="root resolution"
[ "$(NR_GUARDS_ROOT="$A" at nextserver)" = "$A" ] || fail "$label: the variable was not used"
[ "$(NR_GUARDS_ROOT="$T/pA" at nextserver)" = "$A" ] || fail "$label: an npm prefix in the variable was not resolved"
[ "$(at --root "$B" nextserver)" = "$B" ] || fail "$label: --root alone no longer works"
[ "$(NR_GUARDS_ROOT="$A" at --root "$B" nextserver)" = "$B" ] || fail "$label: --root did not win over the variable"
[ "$(NR_GUARDS_ROOT="$A" at --root "" nextserver)" = "$A" ] || fail "$label: an empty --root hid the variable"
[ "$(NR_GUARDS_ROOT="" FAKE_CLI="$B/cli.js" at nextserver)" = "$B" ] || fail "$label: an empty variable is not auto-detect"
mkdir -p "$HOME/.9router" "$T/other"
[ "$(NR_GUARDS_ROOT="$HOME/.9router" FAKE_CLI="$B/cli.js" at nextserver)" = "$B" ] || fail "$label: ~/.9router in the variable is not auto-detect"
label="wrong folder"
NR_GUARDS_ROOT="$T/other" FAKE_CLI="$B/cli.js" FAKE_MODE=real check "$label" 2 "" "" --upgrade 0.5.104 nextserver
has "no 9Router package at/under $T/other (use NR_GUARDS_ROOT DIR)"
NR_GUARDS_ROOT="$T/nowhere" FAKE_CLI="$B/cli.js" FAKE_MODE=real check "$label" 2 "" "" --upgrade 0.5.104 nextserver
has "NR_GUARDS_ROOT $T/nowhere does not exist"
NR_GUARDS_ROOT="$A" FAKE_MODE=real check "$label (--root wins)" 2 "" "" --root "$T/nowhere" --upgrade 0.5.104 nextserver
has "--root $T/nowhere does not exist"
# 12e. A usage error still names the version of the root it was given, as with --root.
NR_GUARDS_ROOT="$A" FAKE_MODE=real check "usage error" 2 0.5.100 0.5.100 --bogus --upgrade
# 12f. --help prints the whole header comment and nothing of the code.
label="help"; "$BASH_UNDER_TEST" "$I" --help >"$T/out" 2>&1; has 'NR_GUARDS_ROOT=DIR'
[ "$(cat "$T/out")" = "$(awk 'NR > 1 { if (!/^#/) exit; print }' "$I")" ] || fail "$label: not exactly the header comment"

# 13. A failed probe leaves its exit code and the end of its reply in the log, before the rollback starts.
# probe <label> <exit code>: a failed upgrade; leaves the one log line about the probe in $line.
probe() {
  label="$1"; local R; R="$(mkroot "$T/p13-$1")"
  FAKE_MODE=real check "$label" 3 0.5.100 0.5.100 --no-restart --root "$R" --upgrade 0.5.104 nextserver
  line="$(grep -F "[guards] routed probe failed: exit code $2, end of its reply: " "$T/out")" || fail "$label: exit code $2 and the reply are not in the log"
  before 'routed probe failed' 'rolling back to'; line="${line#*end of its reply: }"
}
PROBE_RC=7 PROBE_OUT='API Error: 404 model ds/deepseek-v4-flash-vision-exp(max) not found\n' probe non-zero 7
[ "$line" = 'API Error: 404 model ds/deepseek-v4-flash-vision-exp(max) not found' ] || fail "$label: reply not readable: $line"
PROBE_HANG=1 PROBE_OUT='thinking about it' NINEROUTER_UPGRADE_PROBE_TIMEOUT=1 probe time-out 142
[ "$line" = 'thinking about it' ] && has 'timed out after 1s' || fail "$label: $line"
PROBE_OUT='The router\nis fine.' probe wrong-text 0; [ "$line" = 'The router is fine.' ] || fail "$label: $line"
PROBE_OUT='' probe nothing 0; [ "$line" = '(empty)' ] || fail "$label: $line"
# Fake keys, built here so no key-shaped text is in the repository. The last one lies across the 300-character cut.
long="$(printf 'a1B2c%.0s' 1 2 3 4 5 6 7 8)"; pad="$(printf 'word %.0s' $(seq 1 57))"
PROBE_RC=1 PROBE_OUT="Authorization: Bearer fake-1 key sk-fake""2 raw $long \\033[31mred\\033[0m\\r\\aend" probe masked 1
[ "$line" = 'Authorization: Bearer [masked] key [masked] raw [masked] red end' ] || fail "$label: $line"
PROBE_RC=1 PROBE_OUT="$pad sk-$long $pad" probe cut-key 1
[ "${#line}" -le 300 ] || fail "$label: ${#line} characters, want at most 300"
hasnt 'B2ca1'; hasnt "$(printf '\033')"
# A passing probe prints nothing of its reply.
label="passing probe"; R="$(mkroot "$T/p13-pass")"
PROBE_OUT='routing works, said the canary\n' FAKE_MODE=real check "$label" 0 0.5.100 0.5.104 --no-restart --root "$R" --upgrade 0.5.104 nextserver
hasnt canary; hasnt 'routed probe'

# 14. The rollback verdict is in the log before the restart is asked for, for both verdicts (exit codes unchanged).
for v in "3 ok rollback OK" "4 nomarker ROLLBACK INCOMPLETE"; do
  read -r erc kind verdict <<<"$v"; label="verdict before restart ($verdict)"; R="$(mkroot "$T/p14-$erc" ok "$kind")"
  NR_GUARDS_ROOT="$R" FAKE_CLI="$R/cli.js" FAKE_MODE=other check "$label" "$erc" 0.5.100 0.5.100 --upgrade 0.5.104 nextserver
  [ -e "$T/out.at-kickstart" ] || fail "$label: the router was never restarted"
  grep -q "^\[guards\] $verdict: " "$T/out.at-kickstart" || fail "$label: not in the log yet when the restart was asked for"
done
# --no-restart: same rollback, no restart.
label="--no-restart"; R="$(mkroot "$T/p14-nr")"
NR_GUARDS_ROOT="$R" FAKE_CLI="$R/cli.js" FAKE_MODE=other check "$label" 3 0.5.100 0.5.100 --no-restart --upgrade 0.5.104 nextserver
[ ! -e "$T/out.at-kickstart" ] || fail "$label: the router was restarted"

# 15. One run, one restart, after its last guard: no guard restarts the router while the others still have to run.
# calls <what>: the guards and restarts of the last run, in order. T and N = the two guards below, K = a restart.
calls() { local c; c="$(sed 's/^opencode-toolargs$/T/; s/^nextserver .*/N/; s/^kickstart$/K/' "$GUARD_LOG" | tr '\n' ' ')"; [ "$c" = "$1 " ] || fail "$label: ran '$c', want '$1 '"; }
G=(opencode-toolargs nextserver)
# 15a. Control: started by hand the guard does restart the router (its own condition holds here), and the variable stops it.
label="guard by hand"; R="$(mkroot "$T/p15h")"; reset
{ FAKE_CLI="$R/cli.js" "$SK/assets/guards/9router-opencode-toolargs-guard.sh" "$R"; } >/dev/null 2>&1; calls "T K"
label="guard by hand, NINEROUTER_NO_RESTART=1"; R="$(mkroot "$T/p15v")"; reset
NINEROUTER_NO_RESTART=1 FAKE_CLI="$R/cli.js" "$SK/assets/guards/9router-opencode-toolargs-guard.sh" "$R"; calls "T"
# 15b. The upgrade, the rollback after a wrong version (its re-apply is the only pass), and the rollback after a failed probe (two
#      passes, one restart each). With --no-restart: the same guards and no restart.
for v in "0 real 0.5.104 routing_works T N K" "3 other 0.5.100 routing_works T N K" "3 real 0.5.100 no T N K T N K"; do
  read -r erc mode to reply want <<<"$v"
  for nr in "" --no-restart; do
    label="one restart ($mode, probe says $reply${nr:+, $nr})"; R="$(mkroot "$T/p15-$erc-$mode$nr")"; [ -z "$nr" ] || want="${want// K/}"
    NR_GUARDS_ROOT="$R" FAKE_CLI="$R/cli.js" FAKE_MODE="$mode" PROBE_OUT="${reply/_/ }" \
      check "$label" "$erc" 0.5.100 "$to" ${nr:+"$nr"} --upgrade 0.5.104 "${G[@]}"
    calls "$want"
  done
done
# 15c. A plain run: one restart when the bundle changed, none when it did not, none with --no-restart.
plain() { reset; NR_GUARDS_ROOT="$R" FAKE_CLI="$R/cli.js" "$BASH_UNDER_TEST" "$I" "$@" "${G[@]}" >"$T/out" 2>&1 || fail "$label: exit $?"; }
R="$(mkroot "$T/p15p")"; label="plain run, changed"; plain; calls "T N K"
label="plain run, unchanged"; plain; calls "T N"; has 'bundle unchanged'
R="$(mkroot "$T/p15n")"; label="plain run, --no-restart"; plain --no-restart; calls "T N"

echo "PASS: NR_GUARDS_ROOT rollback survives the router restart; failed probe replies are logged masked; the verdict precedes the restart"
echo "PASS: a run restarts the router once, after its last guard; never with --no-restart or an unchanged bundle"
echo "PASS: every --upgrade exit (0,1,2,3,4) ends with one byte-exact 9ROUTER-RESULT line; no line without --upgrade"
