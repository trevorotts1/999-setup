#!/usr/bin/env bash
# The macOS "Keychain Not Found ... x-access-token" pop-up guard.
#
# git's credential helpers are a LIST. A `-c credential.helper=!f(){...}` that is not preceded by an empty
# `-c credential.helper=` is only APPENDED to that list, so after a successful push git also calls the system
# helper (Apple's gitconfig sets `credential.helper osxkeychain`) with `store` and the token: on a box with no
# reachable keychain macOS shows the pop-up, on a box with one the token is silently saved into the keychain.
#
# This test runs the REAL one-shot token-helper functions (remote_git in merge-train.sh and release.sh, sw_net in
# watch-tick.sh) against a local authenticated HTTP git server, with a fake `git-credential-osxkeychain` that logs
# every call, and a fake system gitconfig that names `osxkeychain`. It asserts the fake was never called with `store`.
# Control: the same functions with the empty reset removed DO reach the fake with `store` (so the instrument works).
# A fake token only; nothing touches a real keychain, a real remote or the network (127.0.0.1 only).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; TOOLS="$HERE/../tools"
T="$(mktemp -d "${TMPDIR:-/tmp}/token-helper-keychain.XXXXXX")" || exit 1
SP_PID=""
trap '[ -n "$SP_PID" ] && kill "$SP_PID" 2>/dev/null; rm -rf "$T"' EXIT
FAILS=0
ok() { echo "PASS  $1"; }
no() { echo "FAIL  $1"; FAILS=$((FAILS + 1)); }
command -v python3 >/dev/null && command -v git >/dev/null || { echo "FAIL  python3 and git are required"; exit 1; }

# fake exec-path: every real git helper, but git-credential-osxkeychain is the logging fake (git runs
# `git credential-osxkeychain` out of its exec-path before it looks at PATH, so PATH alone cannot shadow it)
REALXP="$(git --exec-path)"; mkdir -p "$T/xp"
for f in "$REALXP"/*; do ln -s "$f" "$T/xp/$(basename "$f")"; done
rm -f "$T/xp/git-credential-osxkeychain"
printf '#!/bin/sh\necho "$1" >> "%s/calls.log"\ncat >/dev/null\n' "$T" > "$T/xp/git-credential-osxkeychain"
chmod +x "$T/xp/git-credential-osxkeychain"
printf '[credential]\n\thelper = osxkeychain\n' > "$T/system.gitconfig"
# a fake keychain helper on PATH too, for a git whose exec-path lookup is not first
mkdir -p "$T/bin"; cp "$T/xp/git-credential-osxkeychain" "$T/bin/git-credential-osxkeychain"

mkdir -p "$T/srv"; git init -q --bare "$T/srv/r.git"; git -C "$T/srv/r.git" config http.receivepack true
git init -q "$T/work"; git -C "$T/work" -c user.email=t@example.test -c user.name=t commit -q --allow-empty -m init
git -C "$T/work" branch -M main
python3 -I "$HERE/fixtures/git-http-auth-server.py" "$T/srv" "$T/port" >/dev/null 2>&1 &
SP_PID=$!
n=0; while [ ! -s "$T/port" ] && [ $n -lt 100 ]; do sleep 0.1; n=$((n + 1)); done
[ -s "$T/port" ] || { echo "FAIL  the local git server did not start"; exit 1; }
URL="http://127.0.0.1:$(cat "$T/port")/r.git"

export GIT_EXEC_PATH="$T/xp" GIT_CONFIG_SYSTEM="$T/system.gitconfig" GIT_CONFIG_GLOBAL=/dev/null
export PATH="$T/bin:$PATH" GIT_TERMINAL_PROMPT=0

# extract a top-level shell function (from `name() {` to the first line that is exactly `}`) from a tool file
extract_fn() { awk -v n="$2" '$0 ~ "^"n"\\(\\) *\\{" {p=1} p {print} p && /^\}/ {exit}' "$1"; }

# run <label> <function-source> <invocation>: push a fresh branch through the function, report the helper calls
run_case() {
  local label="$1" src="$2" call="$3" br="b$RANDOM$RANDOM"
  rm -f "$T/calls.log"
  git -C "$T/work" branch -q "$br" main
  ( eval "$src"; eval "${call//BRANCH/$br}" ) >"$T/push.out" 2>&1; local rc=$?
  PUSHRC=$rc
  CALLS="$(cat "$T/calls.log" 2>/dev/null | tr '\n' ' ')"
  git ls-remote "$URL" "refs/heads/$br" 2>/dev/null | grep -q . ; REMOTE_HAS=$?
}
# a push the fixture authenticated: the branch must land on the server (else the test proved nothing)
check() { # check <name> <function-source> <invocation> <expect: nostore|store>
  local name="$1" src="$2" call="$3" want="$4"
  [ -n "$src" ] || { no "$name: function not found in the tool file"; return; }
  run_case "$name" "$src" "$call"
  if [ "$PUSHRC" -ne 0 ]; then no "$name: push failed (rc=$PUSHRC): $(head -c 300 "$T/push.out")"; return; fi
  case " $CALLS" in
    *" store "*) [ "$want" = store ] && ok "$name: control reaches the keychain helper with store ($CALLS)" || no "$name: the system keychain helper was called with store ($CALLS)";;
    *) [ "$want" = nostore ] && ok "$name: no store call to the keychain helper (calls: ${CALLS:-none})" || no "$name: control did not reach the keychain helper (calls: ${CALLS:-none}) - the test instrument is broken";;
  esac
}

MT="$(extract_fn "$TOOLS/merge-train.sh" remote_git)"
RL="$(extract_fn "$TOOLS/release.sh" remote_git)"
WT="$(extract_fn "$TOOLS/watch-tick.sh" sw_net)"
. "$TOOLS/safe-git.sh" || { echo "FAIL  tools/safe-git.sh is missing"; exit 1; }
# the empty-reset arg replaced by a harmless one: the pre-fix shape, used as the control
NORES='for i in "${!SAFE_GIT[@]}"; do [ "${SAFE_GIT[$i]}" != credential.helper= ] || SAFE_GIT[$i]=advice.detachedHead=false; done'
nores() { [ -z "$1" ] || printf '%s\n%s\n' "$NORES" "$1"; }

MTCALL='OPTOK=tok123; remote_git -C "'$T'/work" push -q "'$URL'" main:refs/heads/BRANCH'
check "T1 merge-train.sh remote_git (shipped)" "$MT" "$MTCALL" nostore
check "T2 release.sh remote_git (shipped)" "$RL" "$MTCALL" nostore
WTCALL='RP_TOK=(1); RP_ROOT=("'$T'/work"); SW_TOKEN=tok123; SWEEP_NET_TIMEOUT=30; sw_net 0 push -q "'$URL'" main:refs/heads/BRANCH'
check "T3 watch-tick.sh sw_net (shipped)" "$WT" "$WTCALL" nostore

# controls: strip the empty reset and the same code MUST reach the keychain helper
check "C1 merge-train.sh without the reset (control)" "$(nores "$MT")" "$MTCALL" store
check "C2 release.sh without the reset (control)" "$(nores "$RL")" "$MTCALL" store
check "C3 watch-tick.sh without the reset (control)" "$(nores "$WT")" "$WTCALL" store

# the source shape: the token helper stands in safe-git.sh, preceded by the empty reset, and every tool file uses that one
if awk '/credential\.helper=!f\(\)/ { n++; if (prev !~ /-c credential\.helper= *\\?$/) bad=1 } { prev=$0 } END { exit bad || !n }' "$TOOLS/safe-git.sh"; then
  ok "S safe-git.sh: every token credential helper follows an empty credential.helper= reset"
else no "S safe-git.sh: a token credential helper is not preceded by an empty credential.helper= reset"; fi
for f in merge-train.sh release.sh watch-tick.sh; do
  if grep -qF '"${SAFE_GIT[@]}"' "$TOOLS/$f" && ! grep -qF 'credential.helper=!' "$TOOLS/$f"; then ok "S $f: the token goes through SAFE_GIT only"
  else no "S $f: a token credential helper of its own, or SAFE_GIT is not used"; fi
done

[ "$FAILS" -eq 0 ] && { echo "ALL TOKEN-HELPER KEYCHAIN CHECKS PASSED"; exit 0; } || { echo "$FAILS TOKEN-HELPER KEYCHAIN CHECK(S) FAILED"; exit 1; }
