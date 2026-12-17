#!/usr/bin/env bash
# Offline test: ollama-done, ollama-stream-error (opencode-toolargs) and upstream-shape apply on VERBATIM 9router@0.6.3 module excerpts
# (tests/fixtures/9router-bundles/0.6.3/), where the converter header gained `,q="message_stop"` and `onTerminal`, and the non-stream
# handler's locals were renamed. Second run must be a no-op; the patched files must parse.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; G="$HERE/../assets/guards"; INST="$HERE/../scripts/macos/install-9router-guards.sh"; FX="$HERE/fixtures/9router-bundles/0.6.3"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT; export PYTHONDONTWRITEBYTECODE=1
fail=0; ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }
C="$T/9router/app/.next-cli-build/server/chunks"; mkdir -p "$C"; echo '{"name":"9router","version":"0.6.3"}' >"$T/9router/package.json"
cp "$FX/converter.js" "$C/7001.js"; cp "$FX/nonstream.js" "$C/7002.js"
bash "$G/9router-ollama-done-guard.sh" "$T/9router" >"$T/a" 2>&1 && grep -q 'patched \[\[DONE\] on flush\]' "$T/a" && grep -q 'patched \[finish_reason capture\]' "$T/a" && ok "ollama-done applies on 0.6.3" || { bad "ollama-done 0.6.3"; cat "$T/a"; }
python3 "$G/patches/opencode-toolargs/ollama-stream-error-apply.py" "$T/9router" >"$T/b" 2>&1 && grep -q '^patched' "$T/b" && ok "ollama stream error applies on 0.6.3" || { bad "stream error 0.6.3"; cat "$T/b"; }
bash "$G/9router-upstream-shape-guard.sh" "$T/9router" >"$T/c" 2>&1 && grep -q 'patched \[malformed completion -> 502\]' "$T/c" && ok "upstream-shape applies on 0.6.3" || { bad "upstream-shape 0.6.3"; cat "$T/c"; }
node --check "$C/7001.js" && node --check "$C/7002.js" && ok "patched 0.6.3 excerpts parse" || bad "syntax"
before="$(cd "$T" && find . -type f | sort | xargs cksum)"
bash "$G/9router-ollama-done-guard.sh" "$T/9router" >/dev/null 2>&1; bash "$G/9router-upstream-shape-guard.sh" "$T/9router" >/dev/null 2>&1
[ "$before" = "$(cd "$T" && find . -type f | sort | xargs cksum)" ] && ok "second run is a no-op" || bad "not idempotent"
bash "$INST" --check --root "$T/9router" ollama-done upstream-shape >"$T/d" 2>&1; grep -q 'OK   ollama-done' "$T/d" && grep -q 'OK   upstream-shape' "$T/d" && ok "installer --check proves both on 0.6.3" || { bad "installer --check"; cat "$T/d"; }
exit $fail
