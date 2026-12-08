#!/usr/bin/env bash
# FLEETFIX 999-NINEGUARDS regression test. Reproduces, on sandbox installs only, the four causes that ended a fleet roll on a Mac Studio with
# "bash install-9router-guards.sh --upgrade 0.5.128" (no --root) -> exit 4 "ROLLBACK INCOMPLETE", 9router 0.5.123 before and after:
#   1. Wrong copy targeted: autodetect took the first of a fixed prefix list (a stale copy), not the install the launchd job runs; the
#      restart used one fixed label that did not exist (the real one is com.blackceo.999.9router).
#   2. The glm53 regression suite could not load the router's own dependency (undici) from ~/.9router/patches, so every upgrade check and
#      rollback check read as failed.
#   3. The guards did not fit 9router 0.5.116+ (nextserver, cachecontrol, glm53-thinking) and the four-guard family ignored the root given.
#   4. The rollback re-apply loop and the rollback check sent their output to /dev/null.
# It never touches a real 9Router, launchd job, ~/.local/share/999, /opt/homebrew or $HOME: every path is a mktemp sandbox, launchctl and ps are
# fakes (NINEROUTER_LAUNCHCTL / NINEROUTER_PS), the guard scripts and patch assets install into the sandbox (NINEROUTER_BIN_DIR / NINEROUTER_PATCH_DIR).
# Part 5 packs the real published 9router (exact versions below) into the sandbox with npm and runs the whole installer on it; it is skipped
# when npm or the network is missing, unless REQUIRE_NETWORK=1 (CI sets it), in which case that is a failure.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
G="$HERE/../assets/guards"; I="$HERE/../scripts/macos/install-9router-guards.sh"; FX="$HERE/fixtures/9router-bundles/0.5.128"
T="$(mktemp -d "${TMPDIR:-/tmp}/nineguards-fleetfix.XXXXXX")" || exit 2
trap 'rm -rf "$T"' EXIT
T="$(cd "$T" && pwd -P)"   # the installer reports physical paths (macOS /var -> /private/var)
export PYTHONDONTWRITEBYTECODE=1
export NINEROUTER_BIN_DIR="$T/bin" NINEROUTER_PATCH_DIR="$T/patches"
# Port 1: nothing listens there, so the --upgrade health probe can never reach a real router (nor run the claude-nine request that follows it).
export NINEROUTER_PORT=1
fail=0; ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }
NODE="$(command -v node || true)"; [ -n "$NODE" ] || { echo "SKIP: no node on this box"; exit 0; }
UIDN="$(id -u)"

# ---- fakes ---------------------------------------------------------------------------------------------------------------------------------
# launchctl: `print gui/<uid>/<label>` answers (with the ProgramArguments of FAKE_CLI) only for FAKE_LABEL; `kickstart -k gui/<uid>/<label>` is logged.
cat >"$T/launchctl" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "${FAKE_LC_LOG:-/dev/null}"
case "$1" in
  print) [ -n "${FAKE_LABEL:-}" ] && [ "${2##*/}" = "$FAKE_LABEL" ] || exit 113
         printf 'gui/501/%s = {\n\tprogram = /usr/bin/node\n\targuments = {\n\t\t/usr/bin/node\n\t\t%s\n\t}\n}\n' "$FAKE_LABEL" "$FAKE_CLI" ;;
  kickstart) [ "${3##*/}" = "${FAKE_LABEL:-}" ] || exit 113 ;;
esac
exit 0
EOF
# ps: prints FAKE_PS_LINE (one process command line) when set
cat >"$T/ps" <<'EOF'
#!/usr/bin/env bash
[ -z "${FAKE_PS_LINE:-}" ] || printf '%s\n' "$FAKE_PS_LINE"
exit 0
EOF
chmod +x "$T/launchctl" "$T/ps"
export NINEROUTER_LAUNCHCTL="$T/launchctl" NINEROUTER_PS="$T/ps" FAKE_LC_LOG="$T/lc.log"
mkpkg() { mkdir -p "$1"; printf '{"name": "9router", "version": "%s"}\n' "${2:-0.5.123}" >"$1/package.json"; }
# a package whose chunks dir holds the given fixture file(s) as 7001.js, 7002.js ...
mkbundle() { local R="$1"; shift; local C="$R/app/.next-cli-build/server/chunks" i=1 f; mkpkg "$R" 0.5.128; mkdir -p "$C"
  for f in "$@"; do cp "$f" "$C/$((7000+i)).js"; i=$((i+1)); done; }
resolved() { sed -nE 's#^.* at (.*)$#\1#p' "$1" | head -1 | sed -E 's#/app/\.next-cli-build/server/chunks$##'; }

# ---- 1. autodetect follows the install the router actually runs ----------------------------------------------------------------------------
STALE="$T/opt/lib/node_modules/9router"; LIVE="$T/live/lib/node_modules/9router"; mkpkg "$STALE" 0.5.123; mkpkg "$LIVE" 0.5.123
export NINEROUTER_KNOWN_PKGS="$STALE:$LIVE"        # the old fixed list, stale copy first (what /opt/homebrew was on the Mac Studio)
run_detect() { bash "$I" --check --no-restart "$@" >"$T/det.out" 2>&1; resolved "$T/det.out"; }
got="$(FAKE_LABEL=com.blackceo.999.9router FAKE_CLI="$LIVE/cli.js" run_detect)"
[ "$got" = "$LIVE" ] && ok "autodetect: the launchd job's ProgramArguments beat the stale first entry of the fixed list" || { bad "launchd job install not chosen (got '$got', want '$LIVE')"; cat "$T/det.out"; }
got="$(FAKE_LABEL=com.blackceo.9router-localhost FAKE_CLI="$LIVE/cli.js" run_detect)"
[ "$got" = "$LIVE" ] && ok "autodetect: the older com.blackceo.9router-localhost job is read the same way" || bad "localhost-label job install not chosen (got '$got')"
got="$(FAKE_LABEL= FAKE_PS_LINE="/usr/bin/node $LIVE/cli.js --port 20128" run_detect)"
[ "$got" = "$LIVE" ] && ok "autodetect: with no launchd job, the install of the running process is chosen (path may contain spaces)" || bad "running-process install not chosen (got '$got')"
mkdir -p "$T/la"; cat >"$T/la/com.blackceo.999.9router.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>Label</key><string>com.blackceo.999.9router</string>
<key>ProgramArguments</key><array><string>/usr/bin/node</string><string>$LIVE/cli.js</string></array></dict></plist>
EOF
got="$(FAKE_LABEL= NINEROUTER_LAUNCHD_DIR="$T/la" run_detect)"
[ "$got" = "$LIVE" ] && ok "autodetect: a job that launchctl cannot print is read from its plist" || bad "plist install not chosen (got '$got')"
got="$(FAKE_LABEL=com.blackceo.999.9router FAKE_CLI="$LIVE/cli.js" run_detect --root "$STALE")"
[ "$got" = "$STALE" ] && ok "--root still overrides the launchd job" || bad "--root did not override (got '$got')"
got="$(FAKE_LABEL= run_detect)"
[ "$got" = "$STALE" ] && ok "no job, no process: the old fixed list still decides (first entry)" || bad "old list order lost (got '$got')"
unset NINEROUTER_KNOWN_PKGS

# ---- 1b. the restart uses the label that exists --------------------------------------------------------------------------------------------
for lab in com.blackceo.999.9router com.blackceo.9router-localhost; do
  R="$T/ks-$lab/9router"; mkbundle "$R" "$FX/cachecontrol.js"; : >"$T/lc.log"
  FAKE_LABEL="$lab" FAKE_CLI="$R/cli.js" bash "$I" --root "$R" cachecontrol >"$T/ks.out" 2>&1; rc=$?
  other=com.blackceo.9router-localhost; [ "$lab" = "$other" ] && other=com.blackceo.999.9router
  [ $rc -eq 0 ] && grep -q "kickstart -k gui/$UIDN/$lab\$" "$T/lc.log" && ! grep -q "kickstart.*$other" "$T/lc.log" \
    && ok "restart: kickstart goes to $lab (the label that exists)" || { bad "restart label ($lab) rc=$rc"; cat "$T/ks.out" "$T/lc.log"; }
done

# ---- 2. the regression suite resolves the router's own dependencies from the target install --------------------------------------------------
# A stand-in suite that does exactly what the real one does on load: require("undici"), which only exists under <root>/app/node_modules.
SK="$T/skill"; cp -R "$(cd "$HERE/.." && pwd)" "$SK"
cat >"$SK/assets/guards/patches/glm-5.3-thinking/regression-v2.cjs" <<'EOF'
const u=require('undici'); console.log('fixture      : stand-in@test (needs undici)'); console.log('undici loaded: '+u.name); process.exit(0);
EOF
R="$T/dep/9router"; mkbundle "$R" "$FX/cachecontrol.js"; mkdir -p "$R/app/node_modules/undici"; echo 'exports.name="undici-from-target-install";' >"$R/app/node_modules/undici/index.js"
FAKE_LABEL= bash "$SK/scripts/macos/install-9router-guards.sh" --check --root "$R" glm53-thinking >"$T/dep.out" 2>&1; rc=$?
[ $rc -eq 0 ] && grep -q 'OK   glm53-thinking: behavioural regression suite passes' "$T/dep.out" \
  && ok "the glm53 suite loads undici from the target install's own node_modules and its pass is reported" || { bad "suite could not load undici from the target install (rc=$rc)"; cat "$T/dep.out"; }
# "cannot run" is never a pass: the same stand-in with the dependency absent must NOT read OK
rm -rf "$R/app/node_modules"
FAKE_LABEL= bash "$SK/scripts/macos/install-9router-guards.sh" --check --root "$R" glm53-thinking >"$T/dep2.out" 2>&1; rc=$?
[ $rc -ne 0 ] && ! grep -q 'OK   glm53-thinking' "$T/dep2.out" && ok "a suite that cannot load its dependency is a failure, never a pass" || { bad "a suite that cannot run read as a pass (rc=$rc)"; cat "$T/dep2.out"; }
# the three real suites also add the target's node_modules themselves (standalone runs, and the guards that call them)
for f in patches/glm-5.3-thinking/regression-v2.cjs patches/opencode-toolargs/regression.cjs patches/tool-id-sanitize/regression.cjs; do
  grep -q "_initPaths" "$G/$f" && grep -q "app/node_modules" "$G/$f" && ok "$f resolves dependencies from the target install" || bad "$f does not resolve dependencies from the target install"
done

# ---- 3. the guards fit 9router 0.5.116+ (verbatim 0.5.128 excerpts) and honour the root given --------------------------------------------------
R="$T/ns/9router"; mkpkg "$R"; cp "$FX/cli-kill.js" "$R/cli.js"
out="$(bash "$G/9router-nextserver-guard.sh" "$R" 2>&1)"; rc=$?
[ $rc -eq 0 ] && grep -q "__r9OwnNextServerPids" "$R/cli.js" && "$NODE" --check "$R/cli.js" && ok "nextserver: patches the function declared without a parameter (0.5.116+), root argument honoured" || { bad "nextserver on 0.5.128 shape rc=$rc"; echo "$out" | tail -3; }
b1="$(cksum <"$R/cli.js")"; bash "$G/9router-nextserver-guard.sh" "$R" >/dev/null 2>&1; [ $? -eq 0 ] && [ "$b1" = "$(cksum <"$R/cli.js")" ] && ok "nextserver: second run changes nothing" || bad "nextserver not idempotent"
# the older declaration (killAllAppProcesses(appPort)) is still anchored
R="$T/ns2/9router"; mkpkg "$R"; sed 's/function killAllAppProcesses() {/function killAllAppProcesses(appPort) {/' "$FX/cli-kill.js" >"$R/cli.js"
bash "$G/9router-nextserver-guard.sh" "$R" >/dev/null 2>&1; [ $? -eq 0 ] && grep -q "__r9OwnNextServerPids" "$R/cli.js" && ok "nextserver: the pre-0.5.116 declaration (appPort) is still patched" || bad "nextserver lost the old declaration"
# the guards must not silently patch a different install than the one named
R="$T/ns3/9router"; mkpkg "$R"; cp "$FX/cli-kill.js" "$R/cli.js"; cp "$R/cli.js" "$T/ns3.orig"
NINEROUTER_CLI_JS= R9_DIR= bash "$G/9router-nextserver-guard.sh" --check "$T/nowhere" >"$T/ns3.out" 2>&1; rc=$?
[ $rc -ne 0 ] && ok "nextserver: a named root that is not an install is an error, never a fall-through to another install" || bad "nextserver --check on a missing root passed (rc=$rc)"

R="$T/cc/9router"; mkbundle "$R" "$FX/cachecontrol.js"; C="$R/app/.next-cli-build/server/chunks/7001.js"
out="$(bash "$G/9router-cachecontrol-guard.sh" "$R" 2>&1)"; rc=$?
[ $rc -eq 0 ] && grep -qF 'preserveCacheControl:!0/*cc-guard*/&&b===f.h.OPENAI' "$C" && "$NODE" --check "$C" && ok "cachecontrol: forces the flag on and keeps upstream's OPENAI-target gate (0.5.116+ shape)" || { bad "cachecontrol on 0.5.128 shape rc=$rc"; echo "$out" | tail -3; }
out="$(bash "$G/9router-cachecontrol-guard.sh" "$R" 2>&1)"; echo "$out" | grep -q ALREADY && ok "cachecontrol: second run reports already applied" || bad "cachecontrol not idempotent"
R="$T/cc2/9router"; mkbundle "$R" "$FX/cachecontrol.js"; printf '%s\n' 'exports.id=1;exports.ids=[1];exports.modules={1:(a,b,c)=>{let A={preserveCacheControl:!!n.xq[q]?.quirks?.preserveCacheControl};}};' >"$R/app/.next-cli-build/server/chunks/7001.js"
bash "$G/9router-cachecontrol-guard.sh" "$R" >/dev/null 2>&1; grep -qF 'preserveCacheControl:!0/*cc-guard*/}' "$R/app/.next-cli-build/server/chunks/7001.js" && ok "cachecontrol: the pre-0.5.116 shape is still forced on, ungated" || bad "cachecontrol lost the old shape"

# glm53-thinking parts C (transport), D (applier), F (non-stream reasoning) on the 0.5.128 shapes. A bundle with only these parts fails closed (exit 3)
# on the parts it lacks; what must hold is that C, D and F are located and not listed as unresolved.
R="$T/gl/9router"; mkbundle "$R" "$FX/transport.js" "$FX/serializer.js" "$FX/nonstream-reasoning.js"
out="$(bash "$G/9router-glm53-thinking-guard.sh" --check "$R" 2>&1)"; rc=$?
for part in "C transport" "D applier" "F response"; do
  echo "$out" | grep -q "WOULD PATCH \[$part" && ! echo "$out" | grep -q -- "- $part" && ok "glm53-thinking: part '$part' located on the 0.5.128 shape" || { bad "glm53-thinking part '$part' not located"; echo "$out" | tail -8; }
done
# (Applying C, D and F needs the other three parts' targets in the same bundle; the real-bundle part 5 below applies and parses all six.)

# ---- 4. the rollback logs why (nothing goes to /dev/null) -----------------------------------------------------------------------------------
# fake npm: installs a package whose chunks dir holds a bundle no guard can patch, at whatever version is asked
cat >"$T/npm" <<'EOF'
#!/usr/bin/env bash
[ "$1" = install ] || exit 0
while [ $# -gt 0 ]; do case "$1" in --prefix) P="$2"; shift ;; 9router@*) V="${1#9router@}" ;; esac; shift; done
D="$P/lib/node_modules/9router"; rm -rf "$D"; mkdir -p "$D/app/.next-cli-build/server/chunks"
printf '{"name": "9router", "version": "%s"}\n' "$V" >"$D/package.json"; echo 'exports.id=1;exports.ids=[1];exports.modules={};' >"$D/app/.next-cli-build/server/chunks/1.js"
EOF
chmod +x "$T/npm"; export NINEROUTER_NPM="$T/npm"
R="$T/rb/lib/node_modules/9router"; mkbundle "$R" "$FX/cachecontrol.js"; : >"$T/lc.log"
FAKE_LABEL= bash "$I" --no-restart --root "$R" --upgrade 0.5.130 cachecontrol >"$T/rb.out" 2>&1; rc=$?
[ $rc -eq 4 ] && ok "rollback that cannot be proven still exits 4" || bad "rollback exit code $rc (want 4)"
grep -q "rollback re-apply cachecontrol: rc=1" "$T/rb.out" && grep -q "call site not found" "$T/rb.out" && ok "rollback: the re-apply output is in the log, not /dev/null" || { bad "rollback re-apply output missing from the log"; cat "$T/rb.out"; }
grep -q "\[rollback check\] .*MISSING cachecontrol" "$T/rb.out" && grep -q "ROLLBACK INCOMPLETE" "$T/rb.out" && ok "rollback: the check output (which marker is missing) is in the log" || { bad "rollback check output missing from the log"; cat "$T/rb.out"; }
unset NINEROUTER_NPM

# ---- 5. the real published bundles ---------------------------------------------------------------------------------------------------------
# Newest version the guards are PROVEN against by this test: change it only together with a green run of this part on that version.
VERSIONS="${NINEGUARDS_PROVEN_VERSIONS:-0.5.112 0.5.123 0.5.128}"
need_net() { [ "${REQUIRE_NETWORK:-0}" = 1 ] && { bad "$1"; return 0; }; echo "SKIP $1"; }
NPMBIN="$(command -v npm || true)"
if [ -z "$NPMBIN" ]; then need_net "part 5: npm not found"
else
  for v in $VERSIONS; do
    P="$T/real/$v"; mkdir -p "$P/pack" "$P/lib/node_modules"
    if ! (cd "$P/pack" && "$NPMBIN" pack "9router@$v" --silent >/dev/null 2>"$P/pack.err" && tar xzf ./*.tgz -C "$P/pack" && mv "$P/pack/package" "$P/lib/node_modules/9router"); then
      need_net "part 5: cannot npm pack 9router@$v ($(head -c 120 "$P/pack.err" 2>/dev/null))"; continue; fi
    R="$P/lib/node_modules/9router"
    FAKE_LABEL= bash "$I" --no-restart --root "$R" >"$P/inst.out" 2>&1; rc=$?
    n="$(grep -c '^\[guards\] OK ' "$P/inst.out")"
    [ $rc -eq 0 ] && [ "$n" -ge 20 ] && grep -q 'glm53-thinking: behavioural regression suite passes' "$P/inst.out" \
      && ok "9router@$v: all guards apply and are proven, the glm53 regression suite runs and passes ($n proof rows)" || { bad "9router@$v: installer rc=$rc, $n OK rows"; grep -v '^\[guards\] OK ' "$P/inst.out" | tail -12; }
    FAKE_LABEL= bash "$I" --check --no-restart --root "$R" >"$P/chk.out" 2>&1 && ok "9router@$v: --check re-proves every patch (exit 0)" || { bad "9router@$v: --check failed"; tail -5 "$P/chk.out"; }
    # the real suite, run by hand with no NODE_PATH, from a folder that has no node_modules: it must find undici in the target install itself
    (cd "$T" && env -u NODE_PATH "$NODE" "$G/patches/glm-5.3-thinking/regression-v2.cjs" "$R" >"$P/suite.out" 2>&1); src=$?
    [ $src -eq 0 ] && ok "9router@$v: the glm53 suite run standalone (no NODE_PATH) passes" || { bad "9router@$v: standalone glm53 suite rc=$src"; tail -5 "$P/suite.out"; }
    rm -rf "$P/pack"
  done
fi
exit $fail
