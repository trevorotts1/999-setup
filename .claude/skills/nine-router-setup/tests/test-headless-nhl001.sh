#!/bin/bash
# NHL001: locked Keychain -> file token fallback; guards find a Homebrew-prefix install. Fake HOME + fake `security`/`npm`.
set -u
S="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; mkdir -p "$HOME" "$T/bin"
unset CLAUDE_CONFIG_DIR   # keep the fake HOME authoritative even when the runner exports one
fail=0; ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }

# locked keychain: every `security` call fails like SSH (rc 36)
printf '#!/bin/sh\necho "User interaction is not allowed." >&2\nexit 36\n' >"$T/bin/security"; chmod +x "$T/bin/security"
P="$S/scripts/macos/protect-local-state.sh"
out="$(PATH="$T/bin:$PATH" bash "$P" set-token SECRET123 2>&1)"; rc=$?
[ $rc -eq 0 ] && ok "set-token exits 0 with locked Keychain" || bad "set-token rc=$rc"
[ "$(cat "$HOME/.9router/gateway-key")" = "SECRET123" ] && ok "file token written" || bad "file token"
[ "$(stat -f %Lp "$HOME/.9router/gateway-key" 2>/dev/null || stat -c %a "$HOME/.9router/gateway-key")" = "600" ] && ok "file mode 600" || bad "file mode"
case "$out" in *SECRET123*) bad "token printed" ;; *) ok "token never printed" ;; esac
[ "$(printf '%s' "$out" | grep -c 'Keychain unavailable')" = 1 ] && ok "one clear log line" || bad "log line"
[ "$(PATH="$T/bin:$PATH" bash "$P" get-token 2>/dev/null)" = "SECRET123" ] && ok "get-token falls back to file" || bad "get-token"
PATH="$T/bin:$PATH" bash "$P" ensure-600 >/dev/null 2>&1 && ok "ensure-600 continues" || bad "ensure-600"

# guards: Homebrew-style prefix found with no ~/.npm-global install and no arg
mkdir -p "$T/brew/lib/node_modules/9router/app/.next-cli-build"; echo '{}' >"$T/brew/lib/node_modules/9router/package.json"
printf '#!/bin/sh\n[ "$1 $2" = "root -g" ] && echo "%s"\n' "$T/brew/lib/node_modules" >"$T/bin/npm"; chmod +x "$T/bin/npm"
for g in 9router-glm53-thinking-guard.sh 9router-opencode-poll-guard.sh; do
  o="$(PATH="$T/bin:$PATH" NINE_KNOWN_PREFIXES="$T/none" bash "$S/assets/guards/$g" --check 2>&1)"
  case "$o" in *"build dir not found at $HOME/.npm-global"*) bad "$g used npm-global default" ;; *) ok "$g resolved via npm root -g" ;; esac
done
# known-prefix fallback (npm absent from list)
rm "$T/bin/npm"
o="$(PATH="/usr/bin:/bin" NINE_KNOWN_PREFIXES="$T/nope $T/brew/lib/node_modules" bash "$S/assets/guards/9router-glm53-thinking-guard.sh" --check 2>&1)"
case "$o" in *"$HOME/.npm-global"*) bad "known-prefix fallback" ;; *) ok "known-prefix list finds install" ;; esac

# ---- R13 upgrade proof without a readable key (headless) ---------------------------------
# Offline: a copy of the installer beside a stub guard, fake npm/curl/claude-nine, and a stub
# key helper. The key helper's stdout is a fake secret: it must never appear in the output.
REPO="$T/repo"; SK="$REPO/.claude/skills/nine-router-setup"
mkdir -p "$SK/scripts/macos" "$SK/assets/guards/patches/noop" "$REPO/launchers/macos"
cp "$S/scripts/macos/install-9router-guards.sh" "$SK/scripts/macos/install-9router-guards.sh"
printf '#!/bin/sh\nexit 0\n' > "$SK/assets/guards/9router-nextserver-guard.sh"; chmod +x "$SK/assets/guards/9router-nextserver-guard.sh"
printf 'x\n' > "$SK/assets/guards/patches/noop/noop.txt"
I="$SK/scripts/macos/install-9router-guards.sh"
# The repo copy, beside the installer copy (repo/launchers/macos) — the refresh source.
KEYHELPER="$REPO/launchers/macos/get-9router-key.sh"
# The helper claude-nine really runs: apiKeyHelper in $HOME/.claude-nine/settings.json points here.
INSTALLED="$HOME/.local/bin/get-9router-key.sh"
mkdir -p "$HOME/.claude-nine" "$HOME/.local/bin" "$T/up_bin"
printf '{"apiKeyHelper": "~/.local/bin/get-9router-key.sh"}\n' > "$HOME/.claude-nine/settings.json"
printf '#!/bin/sh\nexit 0\n' > "$T/up_bin/curl"; chmod +x "$T/up_bin/curl"
printf '#!/bin/sh\necho called >> "$PROBE_LOG"\n[ -z "${PROBE_HELPER:-}" ] || { "$PROBE_HELPER" >/dev/null 2>&1; echo "$?" >> "$PROBE_HELPER_LOG"; }\nprintf "%%s\\n" "${PROBE_OUT-routing works}"\nexit "${PROBE_RC:-0}"\n' > "$T/up_bin/claude-nine"
chmod +x "$T/up_bin/claude-nine"
cat > "$T/up_npm" <<'NPM'
#!/usr/bin/env bash
while [ $# -gt 0 ]; do case "$1" in --prefix) P="$2"; shift ;; 9router@*) V="${1#9router@}" ;; esac; shift; done
D="$P/lib/node_modules/9router"; mkdir -p "$D"; printf '{"name": "9router", "version": "%s"}\n' "$V" > "$D/package.json"
NPM
chmod +x "$T/up_npm"
mkroot() { local d="$1/lib/node_modules/9router" c="$1/lib/node_modules/9router/app/.next-cli-build/server/chunks"
  mkdir -p "$c" "$d/app/.next-cli-build/server/app/api/usage/stream"
  printf '{"name": "9router", "version": "0.5.100"}\n' > "$d/package.json"
  printf 'var a=1;\n' > "$c/a.js"; printf '/*__r9OwnNextServerPids __r9OwnNextServerPids*/var b=2;\n' > "$d/cli.js"; echo "$d"; }
# Helpers: repo copy exits 0 (file-first reader), or 36 (locked Keychain). Installed copy can be a
# stale July script (exits 36, reads only the Keychain) or the repo copy itself. Both print a fake
# secret that must never appear in installer output.
repo_helper() { printf '#!/bin/sh\necho TOPSECRET-KEY-VALUE-REPO\nexit %s\n' "$1" > "$KEYHELPER"; chmod +x "$KEYHELPER"; }
stale_helper() { printf '#!/bin/sh\necho TOPSECRET-KEY-VALUE-INSTALLED\nexit %s\n' "$1" > "$INSTALLED"; chmod 700 "$INSTALLED"; }
run_up() {  # $1 = log file; rest env assignments already exported by caller
  : > "$1"; PATH="$T/up_bin:$PATH" NINEROUTER_NPM="$T/up_npm" PROBE_LOG="$1" \
    bash "$I" --no-restart --root "$R" --upgrade 0.5.104 nextserver 2>&1; }

# (1) installed helper exits 36, repo helper exists and exits 0: the RC3 case. The installed helper
# is what claude-nine runs, so the probe is skipped with the headless marker, no rollback, exit 0
# (NOT the repo copy's rc=0), and the stale installed file is refreshed from the repo.
repo_helper 0; stale_helper 36
R="$(mkroot "$T/h1")"
out="$(run_up "$T/probe1.log")"; rc=$?
[ $rc -eq 0 ] && ok "(i) installed 36 / repo 0: upgrade accepted (exit 0)" || bad "(i) rc=$rc"
[ "$(printf '%s\n' "$out" | tail -n 1)" = "9ROUTER-RESULT rc=0 from=0.5.100 to=0.5.104 routed=not-run:key-unreadable-headless" ] \
  && ok "(i) machine line carries routed=not-run:key-unreadable-headless" || bad "(i) line: $(printf '%s\n' "$out" | tail -n 1)"
[ ! -s "$T/probe1.log" ] && ok "(i) routed probe not run" || bad "(i) routed probe ran"
cmp -s "$KEYHELPER" "$INSTALLED" && [ "$(stat -f %Lp "$INSTALLED" 2>/dev/null || stat -c %a "$INSTALLED")" = "755" ] \
  && ok "(i) stale installed helper refreshed from repo copy, mode 755" || bad "(i) installed helper not refreshed to repo bytes/mode 755"
case "$out" in *TOPSECRET-KEY-VALUE*) bad "(i) helper stdout printed" ;; *) ok "(i) helper output (the key) never printed" ;; esac

# (2) installed helper stale but readable (exit 0), repo helper differs: refreshed from repo BEFORE
# the routed probe, the probe runs, and what it sees is the refreshed repo helper (rc logged 0).
repo_helper 0; stale_helper 0
R="$(mkroot "$T/h2")"
out="$(PROBE_HELPER="$INSTALLED" PROBE_HELPER_LOG="$T/helper2.log" run_up "$T/probe2.log")"; rc=$?
[ $rc -eq 0 ] && ok "(ii) stale readable helper: upgrade accepted (exit 0)" || bad "(ii) rc=$rc"
[ -s "$T/probe2.log" ] && ok "(ii) routed probe ran" || bad "(ii) routed probe did not run"
cmp -s "$KEYHELPER" "$INSTALLED" && [ "$(stat -f %Lp "$INSTALLED" 2>/dev/null || stat -c %a "$INSTALLED")" = "755" ] \
  && ok "(ii) installed helper equals repo helper after the run (refreshed, mode 755)" || bad "(ii) installed helper not refreshed"
[ "$(cat "$T/helper2.log" 2>/dev/null)" = "0" ] && ok "(ii) probe ran with the refreshed helper (rc 0)" || bad "(ii) probe saw helper rc $(cat "$T/helper2.log" 2>/dev/null)"
[ "$(printf '%s\n' "$out" | tail -n 1)" = "9ROUTER-RESULT rc=0 from=0.5.100 to=0.5.104" ] \
  && ok "(ii) plain result line, no headless marker" || bad "(ii) line: $(printf '%s\n' "$out" | tail -n 1)"
case "$out" in *TOPSECRET-KEY-VALUE*) bad "(ii) helper stdout printed" ;; *) ok "(ii) helper output (the key) never printed" ;; esac

# (3) installed helper already equal to the repo helper: unchanged (same bytes and mode), idempotent,
# probe runs with it.
repo_helper 0; cp "$KEYHELPER" "$INSTALLED"; chmod 755 "$INSTALLED"
before_sha="$(shasum -a 256 "$INSTALLED" | cut -d' ' -f1)"; before_mtime="$(stat -f %m "$INSTALLED" 2>/dev/null || stat -c %Y "$INSTALLED")"
R="$(mkroot "$T/h3")"
out="$(PROBE_HELPER="$INSTALLED" PROBE_HELPER_LOG="$T/helper3.log" run_up "$T/probe3.log")"; rc=$?
after_sha="$(shasum -a 256 "$INSTALLED" | cut -d' ' -f1)"; after_mtime="$(stat -f %m "$INSTALLED" 2>/dev/null || stat -c %Y "$INSTALLED")"
[ $rc -eq 0 ] && ok "(iii) equal helper: upgrade accepted (exit 0)" || bad "(iii) rc=$rc"
[ "$before_sha" = "$after_sha" ] && [ "$before_mtime" = "$after_mtime" ] \
  && ok "(iii) equal installed helper untouched (bytes and mtime)" || bad "(iii) equal installed helper rewritten"
[ -s "$T/probe3.log" ] && ok "(iii) routed probe ran" || bad "(iii) routed probe did not run"
[ "$(cat "$T/helper3.log" 2>/dev/null)" = "0" ] && ok "(iii) probe ran with the installed helper (rc 0)" || bad "(iii) probe helper rc $(cat "$T/helper3.log" 2>/dev/null)"
case "$out" in *TOPSECRET-KEY-VALUE*) bad "(iii) helper stdout printed" ;; *) ok "(iii) helper output (the key) never printed" ;; esac

# (4) #601 kept intact: helper exits 36 (installed == repo, only one copy) -> exit 0 + marker.
repo_helper 36; cp "$KEYHELPER" "$INSTALLED"; chmod 755 "$INSTALLED"
R="$(mkroot "$T/h4")"
out="$(run_up "$T/probe4.log")"; rc=$?
[ $rc -eq 0 ] && ok "#601 helper exit 36: upgrade accepted (exit 0)" || bad "#601 helper exit 36: rc=$rc"
[ "$(printf '%s\n' "$out" | tail -n 1)" = "9ROUTER-RESULT rc=0 from=0.5.100 to=0.5.104 routed=not-run:key-unreadable-headless" ] \
  && ok "#601 helper exit 36: machine line carries routed=not-run:key-unreadable-headless" || bad "#601 helper exit 36: $(printf '%s\n' "$out" | tail -n 1)"
[ ! -s "$T/probe4.log" ] && ok "#601 helper exit 36: routed probe not run" || bad "#601 helper exit 36: routed probe ran"
case "$out" in *TOPSECRET-KEY-VALUE*) bad "#601 helper stdout printed (36)" ;; *) ok "#601 helper output (the key) never printed (36)" ;; esac

# (5) #601 kept intact: helper exits 0, probe fails -> rollback, exit 3, plain result line.
repo_helper 0; cp "$KEYHELPER" "$INSTALLED"; chmod 755 "$INSTALLED"
R="$(mkroot "$T/h5")"
out="$(PROBE_OUT="not the expected reply" PROBE_RC=1 run_up "$T/probe5.log")"; rc=$?
[ $rc -eq 3 ] && ok "#601 helper exit 0, failing probe: rolled back (exit 3)" || bad "#601 helper exit 0 failing probe: rc=$rc"
[ -s "$T/probe5.log" ] && ok "#601 helper exit 0: routed probe ran" || bad "#601 helper exit 0: routed probe did not run"
[ "$(printf '%s\n' "$out" | tail -n 1)" = "9ROUTER-RESULT rc=3 from=0.5.100 to=0.5.100" ] \
  && ok "#601 helper exit 0: plain result line, no headless marker" || bad "#601 helper exit 0 result line: $(printf '%s\n' "$out" | tail -n 1)"
grep -q '"0.5.100"' "$R/package.json" && ok "#601 helper exit 0: previous version restored" || bad "#601 helper exit 0: not restored"
case "$out" in *TOPSECRET-KEY-VALUE*) bad "#601 helper stdout printed (0)" ;; *) ok "#601 helper output (the key) never printed (0)" ;; esac

# (6) no apiKeyHelper in settings, default installed path used: installed stale readable refreshed.
repo_helper 0; stale_helper 0
printf '{}\n' > "$HOME/.claude-nine/settings.json"
R="$(mkroot "$T/h6")"
out="$(PROBE_HELPER="$INSTALLED" PROBE_HELPER_LOG="$T/helper6.log" run_up "$T/probe6.log")"; rc=$?
[ $rc -eq 0 ] && cmp -s "$KEYHELPER" "$INSTALLED" && [ -s "$T/probe6.log" ] \
  && ok "(6) no apiKeyHelper: default ~/.local/bin helper used and refreshed" || bad "(6) rc=$rc or not refreshed"
case "$out" in *TOPSECRET-KEY-VALUE*) bad "(6) helper stdout printed" ;; *) ok "(6) helper output (the key) never printed" ;; esac
printf '{"apiKeyHelper": "~/.local/bin/get-9router-key.sh"}\n' > "$HOME/.claude-nine/settings.json"
exit $fail
