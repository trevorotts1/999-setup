#!/usr/bin/env bash
# Hook Skill test runner. Exit 0 only when every suite passes. A missing prerequisite is a FAIL, never a skip.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; HOOKS="$HERE/../hooks"
command -v python3 >/dev/null || { echo "FAIL: python3 not found" >&2; exit 1; }
command -v node >/dev/null || { echo "FAIL: node not found (workflow-guard tests need Node.js 18+)" >&2; exit 1; }
rc=0
# A CI runner measures 2-4 cores / small RAM, so the live probe would cap generated windows at 3-4 while these suites assert the
# operator-box cap of 10. Pin a fixed fake host (capacity_probe.fixture_host) so every suite is identical on any machine.
export WORKFLOW_GUARD_TEST_HOST="${WORKFLOW_GUARD_TEST_HOST:-32,10}"
# workflow-guard's validate.mjs imports bare acorn (live operator guard); node_modules/ is
# gitignored, so a fresh checkout — local or CI — has none. Install it BEFORE the first suite:
# node-dependent suites must not run against a checkout that has never been installed.
if [ -f "$HOOKS/workflow-guard/package.json" ] && [ ! -d "$HOOKS/workflow-guard/node_modules/acorn" ]; then
  (cd "$HOOKS/workflow-guard" && npm ci --no-audit --no-fund) || rc=1
fi
# rc=1 set inside run() dies with every suite invoked as `(cd ... && run ...)` — those are
# subshells. run() therefore also writes a marker file; the final gate reads the marker, so a
# failing suite can never be reported as "ALL HOOK SKILL TESTS PASSED".
RCF="${TMPDIR:-/tmp}/hookskill-fail.$$"; rm -f "$RCF"
run() { echo "== $*"; "$@" >"${TMPDIR:-/tmp}/hookskill-test.out" 2>&1 && echo "   PASS" || { echo "   FAIL"; tail -25 "${TMPDIR:-/tmp}/hookskill-test.out"; rc=1; echo fail >>"$RCF"; }; }
for t in test_guard.py test_generator.py test_smart_guard.py test_a46_running_at_once.py test_orchestrator_only.py; do
  (cd "$HOOKS/workflow-guard" && run python3 "$t")
done
# test_stop_omission.py is a pytest file (fixtures); install pytest when it is missing rather than skipping the suite.
python3 -c 'import pytest' 2>/dev/null || python3 -m pip install -q pytest 2>/dev/null || python3 -m pip install -q --break-system-packages pytest 2>/dev/null
(cd "$HOOKS/workflow-guard" && run python3 -m pytest -q test_stop_omission.py test_enforcement.py test_enforcement_v22.py test_final_pass.py test_final_staffing.py test_validate_hardening.py test_wiring_check.py)
(cd "$HOOKS/workflow-guard" && run python3 staffing.py --selftest)
(cd "$HOOKS/workflow-guard" && run python3 capacity_probe.py --selftest)
for t in test_hygiene.py test_disk_cleanup.py test_gates.py test_settings_merge.py test_settings_lock.py test_capacity.py test_full_read_guard.py; do run python3 "$HERE/$t"; done
run bash "$HERE/smoke-install.sh"
find "$HOOKS" -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null
[ -s "$RCF" ] && rc=1
rm -f "$RCF"
[ $rc = 0 ] && echo "ALL HOOK SKILL TESTS PASSED" || echo "HOOK SKILL TESTS FAILED"
exit $rc
