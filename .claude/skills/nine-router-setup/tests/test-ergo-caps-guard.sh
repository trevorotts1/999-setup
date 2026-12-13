#!/usr/bin/env bash
# Offline test (no npm, no network, no live router): the ERGO CAPS guard (ROW Q3).
# Fixture: tests/fixtures/9router-bundles/0.5.128/caps24.js — the VERBATIM MODEL_CAPABILITIES table
# literal cut from the published 9Router 0.5.128 chunk 24.js (the table getCapabilitiesForModel reads),
# wrapped as `let k={...};`. It contains no Ergo entry, which is the defect the guard fixes.
# Proves: --check reports without writing; apply inserts both Ergo entries with the ordered caps,
# the file still parses, a second run is a no-op, a pristine backup exists, and unrelated entries
# are preserved byte for byte.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
G="$HERE/../assets/guards/9router-ergo-caps-guard.sh"
FX="$HERE/fixtures/9router-bundles/0.5.128/caps24.js"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fail=0; ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }
NODE="$(command -v node)"; [ -n "$NODE" ] || { echo "FAIL no node"; exit 2; }
[ -x "$G" ] || { echo "FAIL guard missing: $G"; exit 2; }
[ -f "$FX" ] || { echo "FAIL fixture missing: $FX"; exit 2; }

mkroot() { local R="$T/9router" C="$T/9router/app/.next-cli-build/server/chunks"
  mkdir -p "$C"; echo '{"name":"9router","version":"0.5.128"}' >"$R/package.json"; cp "$FX" "$C/24.js"; echo "$R"; }
cks() { (cd "$1" && find . -type f | sort | xargs cksum); }
R="$(mkroot)"; F="$R/app/.next-cli-build/server/chunks/24.js"

# the fixture really lacks Ergo (else the test proves nothing)
grep -qi 'ergo' "$F" && { bad "fixture already contains ergo - defect anchor lost"; } || ok "fixture is the pristine 0.5.128 table with NO ergo entry"

# --check reports, writes nothing
b0="$(cks "$T")"
out="$(bash "$G" --check "$R" 2>&1)"; rc=$?
[ $rc -eq 3 ] && echo "$out" | grep -q 'WOULD PATCH' && ok "--check exits 3 and reports WOULD PATCH" || bad "--check rc=$rc: $out"
[ "$b0" = "$(cks "$T")" ] && ok "--check writes nothing" || bad "--check changed files"

# apply
out="$(bash "$G" "$R" 2>&1)"; rc=$?
[ $rc -eq 0 ] && echo "$out" | grep -q 'patched 1 chunk' && ok "apply exits 0 and reports the patched chunk" || bad "apply rc=$rc: $out"
"$NODE" --check "$F" 2>/dev/null && ok "patched chunk parses (node --check)" || bad "patched chunk does not parse"

# both entries carry the ordered caps
for id in 'ergo:cloud' 'amazon/ergo-1.0'; do
  grep -qF "\"$id\":{reasoning:!0,thinkingFormat:\"openai\",contextWindow:1048576,maxOutput:131072}/*ergo-caps-v1*/" "$F" \
    && ok "$id -> reasoning on, thinkingFormat openai, contextWindow 1048576, maxOutput 131072" \
    || bad "$id entry missing or wrong"
done

# unrelated entries preserved: every pre-existing table entry still appears verbatim in the patched file
python3 - "$FX" "$F" <<'PY' && ok "all pre-existing table entries preserved byte for byte" || bad "an existing entry was altered"
import re, sys
a = open(sys.argv[1], encoding="utf-8").read()
b = open(sys.argv[2], encoding="utf-8").read()
i = a.find('{"sensenova-6.8-flash-lite":{')
ea = re.findall(r'"[^"]+":\{[^{}]*\}', a[i:])
missing = [e for e in ea if e not in b]
added = re.findall(r'"(?:ergo:cloud|amazon/ergo-1\.0)":\{[^{}]*\}', b)
sys.exit(0 if len(ea) > 100 and not missing and len(added) == 2 else 1)
PY

# N8 round 2: NO backup by default; opt-in keeps exactly one pristine copy.
if ls "$R/app/.next-cli-build/server/chunks/"24.js.pre-ergocaps-* >/dev/null 2>&1; then bad "backup written by default (N8)"; else ok "no backup written by default (N8 opt-in)"; fi
R3="$T/optin"; mkroot2() { mkdir -p "$R3/app/.next-cli-build/server/chunks"; echo '{"name":"9router","version":"0.5.128"}' >"$R3/package.json"; cp "$FX" "$R3/app/.next-cli-build/server/chunks/24.js"; }
mkroot2
NINE_BACKUP_ORIG=1 bash "$G" "$R3" >/dev/null 2>&1; rc=$?
ls "$R3/app/.next-cli-build/server/chunks/"24.js.pre-ergocaps-* >/dev/null 2>&1 && ok "opt-in (NINE_BACKUP_ORIG=1): pristine .pre-ergocaps-* backup written" || bad "opt-in backup missing rc=$rc"

# idempotent
b1="$(cks "$T")"
out="$(bash "$G" "$R" 2>&1)"; rc=$?
[ $rc -eq 0 ] && echo "$out" | grep -q 'already applied' && [ "$b1" = "$(cks "$T")" ] && ok "second run is a no-op (already applied, nothing written)" || bad "second run not idempotent rc=$rc: $out"
bash "$G" --check "$R" >/dev/null 2>&1 && ok "--check after apply exits 0" || bad "--check after apply is not 0"

# the caps the resolver would return, evaluated from the patched table as real JS
"$NODE" -e '
const fs=require("fs");const src=fs.readFileSync(process.argv[1],"utf8");
eval(src.replace(/^let k=/,"globalThis.k="));
const want={reasoning:true,thinkingFormat:"openai",contextWindow:1048576,maxOutput:131072};
for(const id of ["ergo:cloud","amazon/ergo-1.0"]){
  const e=k[id]; if(!e){console.error("missing "+id);process.exit(1)}
  for(const [p,v] of Object.entries(want)) if(e[p]!==v){console.error(id+" "+p+"="+e[p]);process.exit(1)}
}
' "$F" && ok "evaluated table returns reasoning:true + 1048576 context for both Ergo ids" || bad "evaluated caps wrong"

# anchor absent -> fail closed, never a silent success
R2="$T/empty"; mkdir -p "$R2/app/.next-cli-build/server/chunks"; echo '{"name":"9router","version":"9.9.9"}' >"$R2/package.json"; echo 'x={};' >"$R2/app/.next-cli-build/server/chunks/1.js"
bash "$G" --check "$R2" >/dev/null 2>&1; rc=$?
[ $rc -eq 3 ] && ok "no anchor -> exits 3 (fail closed)" || bad "no anchor rc=$rc (must be 3)"

[ $fail -eq 0 ] && echo "ALL PASS" || echo "FAILURES PRESENT"
exit $fail
