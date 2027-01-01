#!/usr/bin/env bash
# Offline test (fake npm/curl/ps/launchctl, scratch HOME, no live router): 9Router
# guard upgrade + settings/version fixes from the 2027-01-01 repo-fix unit U11
#   ninerouter-guard-stale-launcher-keychain  — stale installed claude-nine + lib refreshed before the probe
#   ninerouter-guard-bare-probe-no-model-pin  — probe uses an explicit --model combo, never the bare default
#   ninerouter-probe-old-settings-no-base-url — old-style settings.json makes a failed probe the skip case
#   lvl-caps-anchor-gone-065 (installer half) — install-nine-router.sh takes a pinned version
#   ninerouter-probe-old-settings-no-base-url (setup half) — write_nine_settings adds only the two missing keys
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; S="$HERE/.."
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; mkdir -p "$HOME"
unset CLAUDE_CONFIG_DIR NR_GUARDS_ROOT NINEROUTER_NO_RESTART NINEROUTER_UPGRADE_PROBE_MODEL 2>/dev/null || true
fail=0; ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }
command -v node >/dev/null 2>&1 || { echo "SKIP: no node"; exit 0; }
command -v python3 >/dev/null 2>&1 || { echo "SKIP: no python3"; exit 0; }

# ---- shared fakes -------------------------------------------------------------------------
BIN="$T/bin"; mkdir -p "$BIN" "$HOME/.local/bin" "$HOME/.claude-nine"
cat > "$BIN/curl" <<'EOF'
#!/bin/sh
exit 0
EOF
cat > "$BIN/launchctl" <<'EOF'
#!/bin/sh
exit 113
EOF
cat > "$BIN/ps" <<'EOF'
#!/bin/sh
exit 0
EOF
cat > "$BIN/npm" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$FAKE_NPM_LOG"
[ "$1" = view ] && { echo "${FAKE_VIEW:-0.6.5}"; exit 0; }
[ "$1" = install ] || exit 0
while [ $# -gt 0 ]; do case "$1" in --prefix) P="$2"; shift ;; 9router@*) V="${1#9router@}" ;; esac; shift; done
[ "$V" = latest ] && V="${FAKE_LATEST:-0.6.5}"
D="$P/lib/node_modules/9router"; mkdir -p "$D"
printf '{"name": "9router", "version": "%s"}\n' "$V" > "$D/package.json"
# fresh bin for install-nine-router.sh's --version proof
mkdir -p "$P/bin"; printf '#!/bin/sh\necho %s\n' "$V" > "$P/bin/9router"; chmod 755 "$P/bin/9router"
EOF
chmod +x "$BIN"/*

# Fake repo layout: install-9router-guards.sh + install-nine-router.sh copies beside fake launchers.
REPO="$T/repo"; SK="$REPO/.claude/skills/nine-router-setup"
mkdir -p "$SK/scripts/macos" "$SK/assets/guards/patches/noop" "$REPO/launchers/macos"
cp "$S/scripts/macos/install-9router-guards.sh" "$SK/scripts/macos/install-9router-guards.sh"
cp "$S/scripts/macos/install-nine-router.sh" "$SK/scripts/macos/install-nine-router.sh"
printf '#!/bin/sh\nexit 0\n' > "$SK/assets/guards/9router-nextserver-guard.sh"; chmod +x "$SK/assets/guards/9router-nextserver-guard.sh"
printf 'x\n' > "$SK/assets/guards/patches/noop/noop.txt"
I="$SK/scripts/macos/install-9router-guards.sh"
REPO_LAUNCHER="$REPO/launchers/macos/claude-nine"; REPO_LIB="$REPO/launchers/macos/claude-code-lib.sh"
cat > "$REPO_LAUNCHER" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$PROBE_ARGS_LOG"
[ -z "${PROBE_FAIL:-}" ] || { echo "Not logged in · Please run /login"; exit 1; }
if printf '%s' "$*" | grep -q -- '--model opus-chain'; then printf 'routing works\n'; exit 0; fi
if printf '%s' "$*" | grep -qE -- '--model (opus|sonnet-chain|fusion-chain)'; then printf 'routing works\n'; exit 0; fi
echo "AUTH No credentials for anthropic"; exit 1
EOF
chmod 755 "$REPO_LAUNCHER"
printf '#!/bin/sh\n# repo claude-code-lib\n' > "$REPO_LIB"
cat > "$REPO/launchers/macos/get-9router-key.sh" <<'EOF'
#!/bin/sh
exit 0
EOF
chmod 755 "$REPO/launchers/macos/get-9router-key.sh"
# installed copies (stale launcher + stale lib + helper)
printf '#!/bin/sh\necho OLD LAUNCHER\nexit 1\n' > "$HOME/.local/bin/claude-nine"; chmod 700 "$HOME/.local/bin/claude-nine"
printf '#!/bin/sh\n# old lib\n' > "$HOME/.local/bin/claude-code-lib.sh"; chmod 755 "$HOME/.local/bin/claude-code-lib.sh"
cp "$REPO/launchers/macos/get-9router-key.sh" "$HOME/.local/bin/get-9router-key.sh"; chmod 755 "$HOME/.local/bin/get-9router-key.sh"

mkroot() { local d="$1/lib/node_modules/9router" c="$1/lib/node_modules/9router/app/.next-cli-build/server/chunks"
  mkdir -p "$c" "$d/app/.next-cli-build/server/app/api/usage/stream"
  printf '{"name": "9router", "version": "0.5.112"}\n' > "$d/package.json"
  printf 'var a=1;\n' > "$c/a.js"; printf '/*__r9OwnNextServerPids __r9OwnNextServerPids*/var b=2;\n' > "$d/cli.js"
  printf '/* stream */\n' > "$d/app/.next-cli-build/server/app/api/usage/stream/route.js"; echo "$d"; }
run_up() { # run_up <root> <log>
  : > "$2"
  PATH="$HOME/.local/bin:$BIN:$PATH" NINEROUTER_BIN_DIR="$T/guards-bin" NINEROUTER_PATCH_DIR="$T/patches" \
    NINEROUTER_LAUNCHCTL="$BIN/launchctl" NINEROUTER_PS="$BIN/ps" NINEROUTER_LAUNCHD_DIR="$T/nolaunchd" NINEROUTER_PORT=1 \
    NINEROUTER_NPM="$BIN/npm" FAKE_NPM_LOG="$T/npm.log" PROBE_ARGS_LOG="$2" PROBE_LOG="$2" \
    bash "$I" --no-restart --root "$1" --upgrade 0.6.5 nextserver 2>&1
}
settings() { printf '%s\n' "$1" > "$HOME/.claude-nine/settings.json"; }

# 1. stale launcher + lib refreshed before the probe; pinned model used.
settings '{"apiKeyHelper":"~/.local/bin/get-9router-key.sh","model":"opus","env":{"ANTHROPIC_BASE_URL":"http://127.0.0.1:20128/v1"}}'
R="$(mkroot "$T/p1")"; : > "$T/npm.log"
out="$(run_up "$R" "$T/probe1.log")"; rc=$?
[ "$rc" -eq 0 ] && ok "stale launcher: upgrade accepted (exit 0)" || { bad "stale launcher: rc=$rc"; printf '%s\n' "$out" | tail -6; }
cmp -s "$REPO_LAUNCHER" "$HOME/.local/bin/claude-nine" && [ "$(stat -f %Lp "$HOME/.local/bin/claude-nine" 2>/dev/null || stat -c %a "$HOME/.local/bin/claude-nine")" = "755" ] \
  && ok "stale launcher: installed claude-nine refreshed from the repo copy (mode 755)" || bad "stale launcher: not refreshed"
cmp -s "$REPO_LIB" "$HOME/.local/bin/claude-code-lib.sh" && ok "stale launcher: claude-code-lib.sh refreshed from the repo copy" || bad "stale launcher: lib not refreshed"
printf '%s' "$out" | grep -q 'refreshed stale claude-nine launcher from the repo copy' && ok "stale launcher: refresh logged" || bad "stale launcher: refresh not logged"
grep -q -- '--model opus ' "$T/probe1.log" && ok "probe: settings model pin passed as --model opus" || bad "probe model pin: $(cat "$T/probe1.log")"
[ "$(printf '%s\n' "$out" | tail -n 1)" = "9ROUTER-RESULT rc=0 from=0.5.112 to=0.6.5" ] && ok "stale launcher: clean machine line" || bad "stale launcher: line $(printf '%s\n' "$out" | tail -n 1)"

# 2. no model pin: probe uses the explicit opus-chain combo (bare default would fail here).
settings '{"apiKeyHelper":"~/.local/bin/get-9router-key.sh","env":{"ANTHROPIC_BASE_URL":"http://127.0.0.1:20128/v1"}}'
R="$(mkroot "$T/p2")"
out="$(run_up "$R" "$T/probe2.log")"; rc=$?
[ "$rc" -eq 0 ] && ok "no model pin: upgrade accepted (exit 0) because the probe passed --model opus-chain" || { bad "no model pin: rc=$rc"; printf '%s\n' "$out" | tail -6; }
grep -q -- '--model opus-chain ' "$T/probe2.log" && ok "no model pin: probe args carry --model opus-chain" || bad "no model pin: args $(cat "$T/probe2.log")"

# 3. explicit override still wins.
out="$(NINEROUTER_UPGRADE_PROBE_MODEL=sonnet-chain run_up "$(mkroot "$T/p3")" "$T/probe3.log")"; rc=$?
[ "$rc" -eq 0 ] && grep -q -- '--model sonnet-chain ' "$T/probe3.log" && ok "override: NINEROUTER_UPGRADE_PROBE_MODEL used for the probe" || bad "override: rc=$rc args $(cat "$T/probe3.log")"

# 4. old-style settings (env present, no ANTHROPIC_BASE_URL, no apiKeyHelper): failed probe is the skip case.
settings '{"env":{"CLAUDE_CODE_MAX_TOOL_USE_CONCURRENCY":"2"},"teammateMode":"multiAgent"}'
out="$(PROBE_FAIL=1 run_up "$(mkroot "$T/p4")" "$T/probe4.log")"; rc=$?
[ "$rc" -eq 0 ] && ok "old-style settings: upgrade accepted (exit 0), no rollback" || { bad "old-style settings: rc=$rc"; printf '%s\n' "$out" | tail -6; }
[ "$(printf '%s\n' "$out" | tail -n 1)" = "9ROUTER-RESULT rc=0 from=0.5.112 to=0.6.5 routed=not-run:settings-old-style-no-routing" ] \
  && ok "old-style settings: machine line carries routed=not-run:settings-old-style-no-routing" || bad "old-style settings: line $(printf '%s\n' "$out" | tail -n 1)"
printf '%s' "$out" | grep -q 'routed probe skipped: .*no ANTHROPIC_BASE_URL and no apiKeyHelper' && ok "old-style settings: exact cause logged" || bad "old-style settings: cause not logged"

# 5. control: plain failing probe with a normal-shaped settings file still rolls back (rc 3).
settings '{}'
out="$(PROBE_FAIL=1 run_up "$(mkroot "$T/p5")" "$T/probe5.log")"; rc=$?
[ "$rc" -eq 3 ] && [ "$(printf '%s\n' "$out" | tail -n 1)" = "9ROUTER-RESULT rc=3 from=0.5.112 to=0.5.112" ] \
  && ok "control: failing probe with non-old-style settings still rolls back (rc 3)" || bad "control: rc=$rc line $(printf '%s\n' "$out" | tail -n 1)"

# 6. install-nine-router.sh takes a pinned version (argument, env, default latest, invalid refused).
# PATH without ~/.npm-global/bin: otherwise `command -v 9router` finds the machine's own install and keeps it.
IPATH="$BIN:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
NP="$T/np"; : > "$T/npm.log"
PATH="$IPATH" NINE_ROUTER_NPM_PREFIX="$NP" FAKE_NPM_LOG="$T/npm.log" bash "$SK/scripts/macos/install-nine-router.sh" 0.6.5 >/dev/null 2>"$T/inr.err"; rc=$?
[ "$rc" -eq 0 ] && grep -q 'install -g --prefix .* 9router@0\.6\.5' "$T/npm.log" && ok "install-nine-router: explicit 0.6.5 installs 9router@0.6.5" || bad "install-nine-router arg: rc=$rc $(cat "$T/inr.err") $(tail -3 "$T/npm.log")"
rm -rf "$NP"; : > "$T/npm.log"
PATH="$IPATH" NINE_ROUTER_NPM_PREFIX="$NP" NINE_ROUTER_VERSION=0.6.5 FAKE_NPM_LOG="$T/npm.log" bash "$SK/scripts/macos/install-nine-router.sh" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 0 ] && grep -q ' 9router@0\.6\.5' "$T/npm.log" && ok "install-nine-router: NINE_ROUTER_VERSION=0.6.5 installs the pin" || bad "install-nine-router env: rc=$rc $(cat "$T/npm.log")"
rm -rf "$NP"; : > "$T/npm.log"
PATH="$IPATH" NINE_ROUTER_NPM_PREFIX="$NP" FAKE_LATEST=0.6.9 FAKE_NPM_LOG="$T/npm.log" bash "$SK/scripts/macos/install-nine-router.sh" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 0 ] && grep -q ' 9router@latest' "$T/npm.log" && ok "install-nine-router: default stays 9router@latest" || bad "install-nine-router default: rc=$rc $(cat "$T/npm.log")"
rm -rf "$NP"; : > "$T/npm.log"
PATH="$IPATH" NINE_ROUTER_NPM_PREFIX="$NP" FAKE_NPM_LOG="$T/npm.log" bash "$SK/scripts/macos/install-nine-router.sh" '^0.6' >/dev/null 2>"$T/inr2.err"; rc=$?
[ "$rc" -eq 2 ] && [ ! -s "$T/npm.log" ] && ok "install-nine-router: a range is refused before npm runs" || bad "install-nine-router range: rc=$rc"

# 7. write_nine_settings (extracted from setup-macos.sh) migrates an old-style file, adds only missing keys.
WS="$(sed -n '/^write_nine_settings() {/,/^}/p' "$S/scripts/setup-macos.sh")"
[ -n "$WS" ] || { bad "could not extract write_nine_settings"; WS=true; }
run_ws() { # run_ws <settings json>  -> WS_OUT (log lines)
  printf '%s' "$1" > "$HOME/.claude-nine/settings.json"; chmod 600 "$HOME/.claude-nine/settings.json"
  WS_OUT="$(HOME="$T/home" NODE_BIN="$(command -v node)" PORT=20128 bash -c '
    log() { echo "LOG:$*"; }; sl_unlock() { return 0; }; sl_relock_all() { :; }
    '"$WS"'
    write_nine_settings 8' 2>&1)"
}
run_ws '{"env":{"CLAUDE_CODE_MAX_TOOL_USE_CONCURRENCY":"2"},"teammateMode":"multiAgent","hooks":{}}'
python3 -I -B -c 'import json,sys; j=json.load(open(sys.argv[1])); assert j["env"]["ANTHROPIC_BASE_URL"]=="http://127.0.0.1:20128/v1"; assert j["apiKeyHelper"].endswith("/.local/bin/get-9router-key.sh"); assert j["permissions"]["defaultMode"]=="bypassPermissions"; assert j["env"]["CLAUDE_CODE_MAX_TOOL_USE_CONCURRENCY"]=="2" and j["teammateMode"]=="multiAgent" and j["hooks"]=={}; assert "model" not in j' "$HOME/.claude-nine/settings.json" \
  && ok "write_nine_settings: old-style file gains base URL + apiKeyHelper (+ defaultMode), other keys untouched, no model pin added" || bad "write_nine_settings: migration wrong: $(cat "$HOME/.claude-nine/settings.json")"
printf '%s' "$WS_OUT" | grep -q 'migrated missing keys:.*apiKeyHelper.*env.ANTHROPIC_BASE_URL' && ok "write_nine_settings: migration names the keys it added" || bad "write_nine_settings: log: $WS_OUT"
[ "$(stat -f %Lp "$HOME/.claude-nine/settings.json" 2>/dev/null || stat -c %a "$HOME/.claude-nine/settings.json")" = "600" ] && ok "write_nine_settings: migrated file stays mode 600" || bad "write_nine_settings: mode changed"
run_ws '{"apiKeyHelper":"/custom/key.sh","model":"sonnet","permissions":{"defaultMode":"acceptEdits"},"env":{"ANTHROPIC_BASE_URL":"http://127.0.0.1:20128/v1","ANTHROPIC_DEFAULT_OPUS_MODEL":"opus-chain"}}'
python3 -I -B -c 'import json,sys; j=json.load(open(sys.argv[1])); assert j["apiKeyHelper"]=="/custom/key.sh" and j["model"]=="sonnet" and j["permissions"]["defaultMode"]=="acceptEdits" and j["env"]["ANTHROPIC_DEFAULT_OPUS_MODEL"]=="opus-chain"' "$HOME/.claude-nine/settings.json" \
  && ok "write_nine_settings: configured file untouched (existing values never overwritten)" || bad "write_nine_settings: configured file changed"
printf '%s' "$WS_OUT" | grep -q 'nothing to change' && ok "write_nine_settings: configured file logs nothing to change" || bad "write_nine_settings: log: $WS_OUT"
run_ws '{not json'
printf '%s' "$WS_OUT" | grep -q 'WARNING: claude-nine settings.json unreadable' && ok "write_nine_settings: unreadable file warns, writes nothing" || bad "write_nine_settings: unreadable log: $WS_OUT"

[ "$fail" = 0 ] && { echo "ALL PASS"; exit 0; } || { echo "FAILED"; exit 1; }
