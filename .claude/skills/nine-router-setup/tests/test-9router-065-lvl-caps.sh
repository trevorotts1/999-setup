#!/usr/bin/env bash
# Offline test (no npm, no network): fix-9router-lvl-caps.mjs applies on VERBATIM
# 9router@0.6.5 module excerpts (tests/fixtures/9router-bundles/0.6.5/), where the
# levels table moved to `u=[{provider:"antigravity",...` (the old `o=[{pattern:`
# insert anchor is gone), the caps resolver was split into a helper + two
# consumers, and the combo branch renamed its aliases. Filed fault:
# lvl-caps-anchor-gone-065. A genuine shape drift must still refuse (exit 2).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
LVL="$HERE/../scripts/common/fix-9router-lvl-caps.mjs"
FX="$HERE/fixtures/9router-bundles/0.6.5"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }
node --version >/dev/null 2>&1 || { echo "SKIP: no node"; exit 0; }

mkpkg() { # mkpkg <dir> : chunk dir holding every 0.6.5 fixture under its real chunk name
  local d="$1/app/.next-cli-build/server/chunks"; mkdir -p "$d"
  cp "$FX/lvl-caps-1835.js" "$d/1835.js"; cp "$FX/lvl-caps-7843.js" "$d/7843.js"
  cp "$FX/lvl-caps-24.js" "$d/24.js"; cp "$FX/lvl-caps-4334.js" "$d/4334.js"
  cp "$FX/lvl-caps-3445.js" "$d/3445.js"; cp "$FX/lvl-caps-5349.js" "$d/5349.js"
  cp "$FX/lvl-caps-5891.js" "$d/5891.js"; echo "$d"
}

P="$T/pkg"; C="$(mkpkg "$P")"
snap() { (cd "$C" && shasum *.js | shasum | cut -d' ' -f1); }
before="$(snap)"
node "$LVL" --check --pkg "$P" --quiet >/dev/null 2>&1; rc=$?
[ "$rc" -eq 3 ] && [ "$(snap)" = "$before" ] && ok "0.6.5 fixtures: --check exits 3, writes nothing (no false OK on the gone anchor)" || bad "0.6.5 --check rc=$rc changed=$([ "$(snap)" = "$before" ] && echo no || echo yes)"

node "$LVL" --pkg "$P" --quiet >"$T/apply.out" 2>&1; rc=$?
[ "$rc" -eq 10 ] && ok "0.6.5 fixtures: apply exits 10" || { bad "0.6.5 apply rc=$rc"; cat "$T/apply.out"; }
for f in "$C"/*.js; do node --check "$f" >/dev/null 2>&1 || bad "patched $(basename "$f") does not parse"; done
for n in 1835 7843; do
  f="$C/$n.js"
  grep -q 'u=\[{pattern:"\*agnes\*",levels:\["none","low","medium","high","xhigh","max"\]},{pattern:"\*nemotron\*"' "$f" \
    && ok "$n: agnes/nemotron rows inserted at the front of the renamed table" || bad "$n: inserted rows missing"
  grep -q '{provider:"ollama",pattern:"\*mimo\*v2\.6\*",levels:\["none","low","medium","high","xhigh","max"\]}' "$f" \
    && [ "$(grep -o 'pattern:"\*mimo\*v2\.6\*"' "$f" | wc -l | tr -d ' ')" = 2 ] \
    && ok "$n: shipped mimo row rewritten to the ollama all-levels row, opencode row untouched, no duplicate" || bad "$n: mimo rows wrong"
  grep -q '{provider:"ollama",pattern:"\*glm-5\.2\*",levels:\["high","xhigh"\]}' "$f" \
    && ok "$n: ollama glm-5.2 row added" || bad "$n: ollama glm-5.2 row missing"
done
for n in 24 4334; do
  f="$C/$n.js"
  grep -q 'i&&(Number.isFinite(i.contextWindow)&&(e.contextWindow=i.contextWindow)' "$f" \
    && grep -q 'e&&(Number.isFinite(e.contextWindow)&&(a.contextWindow=e.contextWindow)' "$f" \
    && ok "$n: catalog-caps and provider-caps consumers both let declared window win" || bad "$n: declared-window tails missing"
done
grep -q 'let i=J(d,b,c);if(i)for(let a of Object.keys(i))"boolean"==typeof e\[a\]&&(e\[a\]=!0);i&&(Number.isFinite(i.contextWindow)' "$C/3445.js" \
  && grep -q 'let e=J(b,c,d);if(!e)return a;for(let b of Object.keys(e))"boolean"==typeof a\[b\]&&(a\[b\]=!0);e&&(Number.isFinite(e.contextWindow)' "$C/3445.js" \
  && ok "3445: large-bundle copy gets both declared-window tails" || bad "3445: tails missing"
grep -q 'Number.isFinite(b.contextWindow)&&(a.contextWindow=b.contextWindow)' "$C/5349.js" \
  && ok "5349: declared caps source carries contextWindow/maxOutput/reasoning" || bad "5349: E1 edit missing"
grep -q '(0,z.k)(' "$C/5891.js" && grep -q 'c.thinking_levels=__e' "$C/5891.js" \
  && ok "5891: combo inherits thinking_levels via module 72239" || bad "5891: E4 edit missing"

node "$LVL" --pkg "$P" --quiet >/dev/null 2>&1; rc=$?
[ "$rc" -eq 0 ] && ok "0.6.5 fixtures: second apply is a no-op (exit 0)" || bad "0.6.5 second apply rc=$rc"
node "$LVL" --check --pkg "$P" --quiet >/dev/null 2>&1; rc=$?
[ "$rc" -eq 0 ] && ok "0.6.5 fixtures: --check after apply exits 0" || bad "0.6.5 --check after apply rc=$rc"

# Drift controls: a real shape change must still refuse, never guess.
D="$T/drift"; DC="$(mkpkg "$D")"
python3 -I -B -c 'import sys;p=sys.argv[1];s=open(p,encoding="utf-8").read();s=s.replace("[{provider:\"antigravity\",pattern:\"*gemini-helium*\",levels:d.CB}","[{provider:\"nobody\",pattern:\"*gemini-helium*\",levels:d.CB}");open(p,"w",encoding="utf-8").write(s)' "$DC/1835.js"
drift_before="$(cd "$DC" && shasum *.js | shasum | cut -d' ' -f1)"
node "$LVL" --pkg "$D" --quiet >/dev/null 2>&1; rc=$?
node "$LVL" --check --pkg "$D" --quiet >/dev/null 2>&1; crc=$?
[ "$rc" -eq 2 ] && [ "$crc" -eq 2 ] && [ "$(cd "$DC" && shasum *.js | shasum | cut -d' ' -f1)" = "$drift_before" ] \
  && ok "drifted 0.6.5 table head: apply and --check refuse (2), nothing written" || bad "drifted table head: apply=$rc check=$crc"

# Stamped-but-drifted on the 0.6.5 shape: remove max from the stamped generic mimo row.
S="$T/stamp"; SC="$(mkpkg "$S")"
node "$LVL" --pkg "$S" --quiet >/dev/null 2>&1
python3 -I -B -c 'import sys;p=sys.argv[1];s=open(p,encoding="utf-8").read();s=s.replace("{provider:\"ollama\",pattern:\"*mimo*v2.6*\",levels:[\"none\",\"low\",\"medium\",\"high\",\"xhigh\",\"max\"]}","{provider:\"ollama\",pattern:\"*mimo*v2.6*\",levels:[\"none\",\"low\",\"medium\",\"high\",\"xhigh\"]}");open(p,"w",encoding="utf-8").write(s)' "$SC/1835.js"
st_before="$(cd "$SC" && shasum *.js | shasum | cut -d' ' -f1)"
node "$LVL" --check --pkg "$S" --quiet >/dev/null 2>&1; crc=$?
node "$LVL" --pkg "$S" --quiet >/dev/null 2>&1; arc=$?
[ "$crc" -eq 2 ] && [ "$arc" -eq 2 ] && [ "$(cd "$SC" && shasum *.js | shasum | cut -d' ' -f1)" = "$st_before" ] \
  && ok "stamped 0.6.5 chunk with drifted levels refuses (2), untouched" || bad "stamped drift: check=$crc apply=$arc"

[ "$fail" = 0 ] && { echo "ALL PASS"; exit 0; } || { echo "FAILED"; exit 1; }
