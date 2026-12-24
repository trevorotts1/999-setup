#!/usr/bin/env python3
# heartbeat.py — takes the old Drama Studio heartbeat job off a computer (U15, retired by R-POP-6).
#
# The job was a native timer whose one task was the desktop notice. Both are gone. Nothing here
# can install, load or run a timer any more; what is left finds the old job and removes it.
# scripts/auto-update-mac.sh does the same on every update of a Mac.
#
# Usage:
#   heartbeat.py uninstall [--dir D] [--dry-run]
#   heartbeat.py status [--dir D]
#
# EXIT CODES
#   0  fine
#   2  a named refusal: AF-DS-HEARTBEAT (non-absolute path, no command)
import argparse
import os
import subprocess
import sys

LABEL = "com.blackceo.drama-studio.heartbeat"
TASK_NAME = "DramaStudioHeartbeat"
REFUSE = "AF-DS-HEARTBEAT"


# ---------------------------------------------------------------- paths (all absolute)
def home_dir():
    return os.path.realpath(os.path.expanduser("~"))


def default_plist_dir():
    return os.path.join(home_dir(), "Library", "LaunchAgents")


def plist_path(d=None):
    return os.path.join(d or default_plist_dir(), LABEL + ".plist")


def refuse(msg):
    sys.stderr.write("%s refused: %s\n" % (REFUSE, msg))
    return 2


# ---------------------------------------------------------------- commands
def cmd_uninstall(a):
    if sys.platform == "win32":
        if a.dry_run:
            sys.stdout.write("dry-run: would remove task %s\n" % TASK_NAME)
            return 0
        subprocess.run(["schtasks", "/delete", "/tn", TASK_NAME, "/f"], check=False)
        sys.stdout.write("removed task: %s\n" % TASK_NAME)
        return 0
    target = plist_path(a.dir)
    if not os.path.isabs(target):
        return refuse("timer path is not absolute: %s" % target)
    if a.dry_run:
        sys.stdout.write("dry-run: would remove %s\n" % target)
        return 0
    subprocess.run(["launchctl", "unload", target], check=False)
    try:
        os.remove(target)
    except FileNotFoundError:
        pass
    sys.stdout.write("removed: %s\n" % target)
    return 0


def cmd_status(a):
    target = plist_path(a.dir)
    installed = os.path.isfile(target)
    loaded = False
    if sys.platform == "darwin" and installed:
        p = subprocess.run(["launchctl", "list"], capture_output=True, text=True, check=False)
        loaded = LABEL in (p.stdout or "")
    sys.stdout.write("installed: %s\n" % installed)
    sys.stdout.write("loaded: %s\n" % loaded)
    sys.stdout.write("plist: %s\n" % target)
    sys.stdout.write("label: %s\n" % LABEL)
    return 0


def main(argv):
    ap = argparse.ArgumentParser(add_help=True)
    sub = ap.add_subparsers(dest="cmd")
    for name in ("uninstall", "status"):
        p = sub.add_parser(name)
        p.add_argument("--dir", default=None)
        if name == "uninstall":
            p.add_argument("--dry-run", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    if not a.cmd:
        sys.stderr.write("%s need one of uninstall, status\n" % REFUSE)
        return 2
    return {"uninstall": cmd_uninstall, "status": cmd_status}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
