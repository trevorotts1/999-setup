#!/usr/bin/env python3
# prove_heartbeat.py — the runnable proof that the Drama Studio heartbeat job is retired (R-POP-6).
#
# heartbeat.py used to install a native timer that sent the desktop notice. It can now only take
# that job off a computer. Each property is proven twice: once on the real heartbeat.py and once on
# a planted-bad copy that carries exactly one defect. A check counts only when the real run passes
# AND the planted-bad run is CAUGHT. A plant that stays green is vacuous and the prover exits 2.
#
#   1 no timer       — no command installs, prints or runs a timer, and none writes a file
#   2 uninstall      — the old job is unloaded and its file removed; --dry-run touches nothing
#   3 absolute paths — a relative target is refused
#   4 never Claude   — no code path starts a Claude process or osascript (the old notice)
#
# It installs, loads, unloads or removes NOTHING live: launchctl is a fake at the front of PATH in
# every run, and every target is a scratch folder.
#
# EXIT CODES
#   0  every check passed and every planted-bad control was caught
#   2  a named check failed, a planted-bad control was NOT caught, or a plant was vacuous
#   3  the prover could not run (heartbeat.py missing)
import ast
import os
import shutil
import subprocess
import sys
import tempfile

PY = sys.executable or "python3"
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
HEARTBEAT = os.path.join(SKILL, "heartbeat.py")

BOX = "trevor-macmini"
UNIT = "U15-U1"
PLIST = "com.blackceo.drama-studio.heartbeat.plist"
RETIRED = ("install", "print-plist", "print-task-xml", "beat")
TRAPS = ("claude", "claude-nine", "claude-code", "osascript")

TMP = None
PLANTED = None
FAILED = []
VACUOUS = []


class PlantError(Exception):
    pass


# ---------------------------------------------------------------- helpers
def run_hb(script, args):
    """One run with the fakes at the FRONT of PATH: launchctl logs its argv, a trap logs its name."""
    env = dict(os.environ, PATH=os.path.join(TMP, "bin") + os.pathsep + os.environ.get("PATH", ""))
    p = subprocess.run([PY, script] + args, env=env, cwd=TMP, capture_output=True, text=True, timeout=90)
    return p.returncode, p.stdout, p.stderr


def make_fakes():
    d = os.path.join(TMP, "bin")
    os.makedirs(d)
    for name in TRAPS + ("launchctl",):
        log, line = ("launchctl.log", "$*") if name == "launchctl" else ("trap.log", "$0")
        p = os.path.join(d, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\necho \"%s\" >> '%s'\nexit 0\n" % (line, os.path.join(TMP, log)))
        os.chmod(p, 0o755)


def read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except Exception:
        return ""


def plant(name, old, new):
    src = read(HEARTBEAT)
    if old not in src:
        raise PlantError("plant %s: anchor not found (the plant would be vacuous)" % name)
    dest = os.path.join(PLANTED, name + ".py")
    with open(dest, "w", encoding="utf-8") as fh:
        fh.write(src.replace(old, new, 1))
    return dest


def say(ok, name, why):
    print("%-4s %s%s" % ("PASS" if ok else "FAIL", name, (" — " + why) if why else ""))
    return ok


def old_job(tag):
    """A scratch LaunchAgents folder that still holds the old job's file."""
    d = os.path.join(TMP, tag)
    os.makedirs(d)
    with open(os.path.join(d, PLIST), "w", encoding="utf-8") as fh:
        fh.write("<plist/>")
    return d


def planted_claude_targets(source):
    """Basenames of every program a spawn/exec/system call in `source` names as claude*."""
    hits = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = getattr(f, "attr", None) or (f.id if isinstance(f, ast.Name) else "")
        if name not in ("run", "Popen", "system", "execv", "execvp", "execl", "execve",
                        "spawnv", "spawnvp", "spawnl", "check_output", "call"):
            continue
        if not node.args:
            continue
        first = node.args[0]
        vals = first.elts if isinstance(first, (ast.List, ast.Tuple)) else [first]
        for v in vals:
            if isinstance(v, ast.Constant) and isinstance(v.value, str) \
                    and os.path.basename(v.value).lower().startswith("claude"):
                hits.append(v.value)
    return hits


# ---------------------------------------------------------------- checks
def check_no_timer():
    """(1) every command that made or ran the timer is refused, and nothing is written."""
    empty = os.path.join(TMP, "no-timer")
    os.makedirs(empty)
    rcs = [run_hb(HEARTBEAT, [cmd])[0] for cmd in RETIRED] + [run_hb(HEARTBEAT, ["install", "--dir", empty])[0]]
    real_ok = all(rc == 2 for rc in rcs) and os.listdir(empty) == []

    bad = plant("installs-again", "def main(argv):\n",
                'def main(argv):\n    if argv[0] == "install":\n'
                '        open(plist_path(argv[2]), "w").close()\n        return 0\n')
    rcb, _o, _e = run_hb(bad, ["install", "--dir", empty])
    caught = rcb == 0 and os.listdir(empty) == [PLIST]
    return say(real_ok and caught, "no-timer",
               "retired commands refused=%s | planted installs-again caught=%s" % (real_ok, caught))


def check_uninstall():
    """(2) uninstall unloads the old job and removes its file, twice in a row is fine."""
    d = old_job("un")
    target = os.path.join(d, PLIST)
    rc0, _o, _e = run_hb(HEARTBEAT, ["uninstall", "--dry-run", "--dir", d])
    dry_ok = rc0 == 0 and os.path.isfile(target) and read(os.path.join(TMP, "launchctl.log")) == ""
    rc1, _o, _e = run_hb(HEARTBEAT, ["uninstall", "--dir", d])
    gone_ok = rc1 == 0 and os.listdir(d) == [] \
        and read(os.path.join(TMP, "launchctl.log")).strip() == "unload " + target
    again_ok = run_hb(HEARTBEAT, ["uninstall", "--dir", d])[0] == 0

    d2 = old_job("un-bad")
    run_hb(plant("keeps-the-file", "        os.remove(target)\n", "        pass\n"), ["uninstall", "--dir", d2])
    caught = os.listdir(d2) == [PLIST]
    return say(dry_ok and gone_ok and again_ok and caught, "uninstall",
               "dry-run touched nothing=%s unloaded and removed=%s second run fine=%s | planted keeps-the-file caught=%s"
               % (dry_ok, gone_ok, again_ok, caught))


def check_absolute_paths():
    """(3) a relative target is refused: uninstall must never act on wherever it was started."""
    old_job("rel")
    target = os.path.join(TMP, "rel", PLIST)
    rc, _o, err = run_hb(HEARTBEAT, ["uninstall", "--dir", "rel"])
    real_ok = rc == 2 and "not absolute" in err and os.path.isfile(target)

    bad = plant("relative-path", "    if not os.path.isabs(target):\n", "    if False:\n")
    rc2, _o, _e = run_hb(bad, ["uninstall", "--dir", "rel"])
    caught = rc2 == 0 and not os.path.exists(target)
    return say(real_ok and caught, "absolute-paths",
               "relative target refused=%s | planted relative-path caught=%s" % (real_ok, caught))


def check_never_starts_claude():
    """(4) THE HARD CLAUSE. No code path may start a Claude process, or osascript.

    Leg A — a live trap: fake launchers sit at the FRONT of PATH and record their name if ever run.
    Leg B — a source scan: no spawn/exec/system call in heartbeat.py names a claude binary.
    Leg C — a planted-bad copy that DOES spawn `claude` must be caught by both.
    """
    d = old_job("nc")
    for args in [[], ["status", "--dir", d], ["uninstall", "--dir", d]] + [[cmd] for cmd in RETIRED]:
        run_hb(HEARTBEAT, args)
    trap = os.path.join(TMP, "trap.log")
    trap_ok = read(trap) == ""
    static_ok = planted_claude_targets(read(HEARTBEAT)) == []

    bad = plant("spawns-claude", "def cmd_status(a):\n",
                'def cmd_status(a):\n    subprocess.run(["claude", "-p", "hello"], check=False)\n')
    run_hb(bad, ["status", "--dir", d])
    caught = read(trap).strip() != "" and planted_claude_targets(read(bad)) != []
    return say(trap_ok and static_ok and caught, "never-starts-claude",
               "trap silent on every command=%s | source spawns no claude=%s | planted spawns-claude caught=%s"
               % (trap_ok, static_ok, caught))


CHECKS = [check_no_timer, check_uninstall, check_absolute_paths, check_never_starts_claude]


def main():
    global TMP, PLANTED
    if not os.path.isfile(HEARTBEAT):
        print("prover cannot run: missing %s" % HEARTBEAT, file=sys.stderr)
        return 3
    TMP = os.path.realpath(tempfile.mkdtemp(prefix="%s-%s-" % (BOX, UNIT)))
    PLANTED = os.path.join(TMP, "planted")
    os.makedirs(PLANTED)
    make_fakes()
    print("prover scratch: %s" % TMP)
    try:
        for fn in CHECKS:
            try:
                if not fn():
                    FAILED.append(fn.__name__)
            except PlantError as exc:
                VACUOUS.append("%s: %s" % (fn.__name__, exc))
                print("FAIL %s — %s" % (fn.__name__, exc))
            except subprocess.TimeoutExpired:
                FAILED.append(fn.__name__)
                print("FAIL %s — a run exceeded the timeout" % fn.__name__)
        print("-" * 72)
        if VACUOUS:
            for v in VACUOUS:
                print("VACUOUS PLANT: %s" % v)
            return 2
        if FAILED:
            print("prover: %d/%d checks failed: %s" % (len(FAILED), len(CHECKS), ", ".join(FAILED)))
            return 2
        print("prover: %d/%d checks passed, every planted-bad control was caught"
              % (len(CHECKS), len(CHECKS)))
        return 0
    finally:
        shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
