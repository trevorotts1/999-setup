#!/usr/bin/env python3
"""The main agent only orchestrates (Trevor's order; DEC6 audit rows P1#19 and P7#27).

Proved broken on main: the DEC6 conductor ran 9 QC checks inline, ran Docker and kicked
9Router 4 times, and every one of those Bash calls passed the guard because the fence only
governs a session that registered a program run root - and that conductor never did.

This test uses the REAL hook entry point (guard.py hook, PreToolUse) with NO program
registered (the DEC6 condition) and asserts each of those classes is refused by the
orchestrator-session rule, that read-only inspection still passes, and that a subagent
(payload carries agent_id) still does the work. On a guard without the rule every
assertion fails, which is the main-baseline behaviour this test exists to catch.

Exit 0 = every assertion held; 1 = at least one failed; 2 = tooling.
Fixtures only: a private state dir and cwd under $TMPDIR; nothing live is touched.
"""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE_ROOT = tempfile.mkdtemp(prefix="orch-only-", dir=os.environ.get("TMPDIR") or None)
os.environ["WORKFLOW_GUARD_STATE"] = os.path.join(STATE_ROOT, "state")
CWD = Path(STATE_ROOT) / "work"
CWD.mkdir(parents=True)
spec = importlib.util.spec_from_file_location("guard_orch_only", HERE / "guard.py")
guard = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = guard
spec.loader.exec_module(guard)

FAILS = []


def pre(tool, tool_input, agent_id=None):
    data = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
            "session_id": "main-orchestrator", "cwd": str(CWD)}
    if agent_id:
        data["agent_id"] = agent_id
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        rc = guard.hook(data)
    return rc, err.getvalue()


def check(label, ok, detail):
    print(("PASS " if ok else "FAIL ") + label + ("  [" + detail[:160] + "]" if not ok else ""))
    if not ok:
        FAILS.append(label)


def denied(label, cmd):
    rc, err = pre("Bash", {"command": cmd})
    check(label, rc == 2 and "main agent only orchestrates" in err, "exit=%r stderr=%r" % (rc, err.strip()))


def allowed(label, cmd):
    rc, err = pre("Bash", {"command": cmd})
    check(label, rc == 0, "exit=%r stderr=%r" % (rc, err.strip()))


# --- the three classes the audit caught the orchestrator running itself --------------------------
denied("docker-run-denied", "docker run -d alpine")
denied("docker-stop-denied", "docker stop $(docker ps -q)")
denied("docker-prune-denied", "sudo docker system prune -f")
denied("docker-compose-denied", "docker-compose up -d")
denied("docker-prefixed-denied", "cd /tmp && docker ps -a")
denied("ninerouter-kickstart-denied", "launchctl kickstart -k gui/501/com.ninerouter")
denied("ninerouter-pkill-denied", "pkill -f 9Router")
denied("ninerouter-pm2-restart-denied", "pm2 restart 9router")
denied("openclaw-gateway-restart-denied", "openclaw gateway restart")

# --- QC checks are done by a visible workflow, never inline by the conductor --------------------
denied("inline-pytest-denied", "python3 -m pytest -q tests/unit/test_x.py")
denied("inline-node-test-denied", "node --test tests/a.test.js")
denied("inline-check-script-denied", "bash scripts/check-release-pin.py --check")

# --- inspection and ordinary conductor work still pass -----------------------------------------
allowed("docker-ps-allowed", "docker ps")
allowed("launchctl-list-allowed", "launchctl list | grep -i router")
allowed("pm2-list-allowed", "pm2 list")
allowed("gateway-status-allowed", "openclaw gateway status")
allowed("router-probe-allowed", "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:20128/v1/models")
allowed("read-ticket-allowed", "cat tickets/CORE-01-r1.json")
allowed("git-status-allowed", "git status --short")
allowed("search-allowed", "rg -n orchestrator guard.py")

# --- a subagent does the work, which is the point of the order ----------------------------------
rc, err = pre("Bash", {"command": "docker ps"}, agent_id="builder-agent-1")
check("subagent-docker-passes", rc == 0, "exit=%r stderr=%r" % (rc, err.strip()))
rc, err = pre("Bash", {"command": "python3 -m pytest -q tests/unit/test_x.py"}, agent_id="qc-agent-1")
check("subagent-qc-passes", rc == 0, "exit=%r stderr=%r" % (rc, err.strip()))

# --- the rule is a floor, not a replacement: a registered program still gets the fence ---------
guard.write_txn([("INSERT INTO programs(session,run_root,registered) VALUES(?,?,?)",
                  ("prog-session", str(CWD), time.time()))])
data = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "prog-session",
        "cwd": str(CWD), "tool_input": {"command": "rm %s" % (CWD / "x")}}
err = io.StringIO()
with contextlib.redirect_stderr(err):
    rc = guard.hook(data)
check("program-fence-still-applies", rc == 2, "exit=%r stderr=%r" % (rc, err.getvalue().strip()))

print("ORCHESTRATOR-ONLY: %d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
