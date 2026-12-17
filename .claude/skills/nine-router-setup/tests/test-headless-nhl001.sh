#!/bin/bash
# NHL001: locked Keychain -> file token fallback; guards find a Homebrew-prefix install. Fake HOME + fake `security`/`npm`.
set -u
S="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; mkdir -p "$HOME" "$T/bin"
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
# The stubbed helper lives where the installer resolves it by relative path (repo/launchers/macos).
KEYHELPER="$REPO/launchers/macos/get-9router-key.sh"
mkdir -p "$T/up_bin"
printf '#!/bin/sh\nexit 0\n' > "$T/up_bin/curl"; chmod +x "$T/up_bin/curl"
printf '#!/bin/sh\necho called >> "$PROBE_LOG"\nprintf "%%s\\n" "$PROBE_OUT"\nexit "${PROBE_RC:-0}"\n' > "$T/up_bin/claude-nine"
chmod +x "$T/up_bin/claude-nine"
cat > "$T/up_npm" <<'NPM'
#!/usr/bin/env bash
while [ $# -gt 0 ]; do case "$1" in --prefix) P="$2"; shift ;; 9router@*) V="${1#9router@}" ;; esac; shift; done
D="$P/lib/node_modules/9router"; mkdir -p "$D"; printf '{"name": "9router", "version": "%s"}\n' "$V" > "$D/package.json"
NPM
chmod +x "$T/up_npm"
printf '#!/bin/sh\necho TOPSECRET-KEY-VALUE\nexit 36\n' > "$KEYHELPER"; chmod +x "$KEYHELPER"
mkroot() { local d="$1/lib/node_modules/9router" c="$1/lib/node_modules/9router/app/.next-cli-build/server/chunks"
  mkdir -p "$c" "$d/app/.next-cli-build/server/app/api/usage/stream"
  printf '{"name": "9router", "version": "0.5.100"}\n' > "$d/package.json"
  printf 'var a=1;\n' > "$c/a.js"; printf '/*__r9OwnNextServerPids __r9OwnNextServerPids*/var b=2;\n' > "$d/cli.js"; echo "$d"; }
# (1) key helper exits 36: no routed probe, no rollback, exit 0 with the headless marker.
R="$(mkroot "$T/h1")"; : > "$T/probe1.log"
out="$(PATH="$T/up_bin:$PATH" NINEROUTER_NPM="$T/up_npm" PROBE_LOG="$T/probe1.log" \
  bash "$I" --no-restart --root "$R" --upgrade 0.5.104 nextserver 2>&1)"; rc=$?
[ $rc -eq 0 ] && ok "helper exit 36: upgrade accepted (exit 0)" || bad "helper exit 36: rc=$rc"
[ "$(printf '%s\n' "$out" | tail -n 1)" = "9ROUTER-RESULT rc=0 from=0.5.100 to=0.5.104 routed=not-run:key-unreadable-headless" ] \
  && ok "helper exit 36: machine line carries routed=not-run:key-unreadable-headless" || bad "helper exit 36: $(printf '%s\n' "$out" | tail -n 1)"
[ ! -s "$T/probe1.log" ] && ok "helper exit 36: routed probe not run" || bad "helper exit 36: routed probe ran"
case "$out" in *TOPSECRET-KEY-VALUE*) bad "helper stdout printed (36)" ;; *) ok "helper output (the key) never printed (36)" ;; esac
# (2) key helper exits 0, probe fails: unchanged behaviour, rollback, exit 3, plain result line.
printf '#!/bin/sh\necho TOPSECRET-KEY-VALUE\nexit 0\n' > "$KEYHELPER"; chmod +x "$KEYHELPER"
R="$(mkroot "$T/h2")"; : > "$T/probe2.log"
out="$(PATH="$T/up_bin:$PATH" NINEROUTER_NPM="$T/up_npm" PROBE_LOG="$T/probe2.log" PROBE_OUT="not the expected reply" PROBE_RC=1 \
  bash "$I" --no-restart --root "$R" --upgrade 0.5.104 nextserver 2>&1)"; rc=$?
[ $rc -eq 3 ] && ok "helper exit 0, failing probe: rolled back (exit 3)" || bad "helper exit 0 failing probe: rc=$rc"
[ -s "$T/probe2.log" ] && ok "helper exit 0: routed probe ran" || bad "helper exit 0: routed probe did not run"
[ "$(printf '%s\n' "$out" | tail -n 1)" = "9ROUTER-RESULT rc=3 from=0.5.100 to=0.5.100" ] \
  && ok "helper exit 0: plain result line, no headless marker" || bad "helper exit 0 result line: $(printf '%s\n' "$out" | tail -n 1)"
grep -q '"0.5.100"' "$R/package.json" && ok "helper exit 0: previous version restored" || bad "helper exit 0: not restored"
case "$out" in *TOPSECRET-KEY-VALUE*) bad "helper stdout printed (0)" ;; *) ok "helper output (the key) never printed (0)" ;; esac
exit $fail
