#!/usr/bin/env python3
"""The 999 runner process: the vendored builder plus the runner's half of the watchdog twin.

`bin/presentation-999 --start` starts this program instead of `runner.doors.claude` directly.
It runs the same builder in this process, so this process holds `runner.lock`; the twin
watches that lock and starts this command again when it is gone. While the lock is held a
small keeper thread:
  * writes `runner.pid` where the twin and tests can see the live runner;
  * runs the skill's first-run watchdog step once (`host/watchdog_first_run.py`): installs
    the computer's reboot timer for this run and starts the twin;
  * checks the twin every 60 seconds and starts it again when it is gone.

The runner itself is untouched (vendored byte copy from onboarding). Arguments after the
program name are passed straight to `runner.doors.claude.main`.
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

HOST_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = HOST_DIR.parent / "scripts"
for _path in (str(SCRIPTS_DIR), str(HOST_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import watchdog_first_run  # noqa: E402
from runner import watchdog  # noqa: E402
from runner.doors import claude as door  # noqa: E402


def _run_dir(argv):
    for index, token in enumerate(argv):
        if token == "--run-dir" and index + 1 < len(argv):
            return Path(argv[index + 1]).expanduser().resolve()
        if token.startswith("--run-dir="):
            return Path(token.split("=", 1)[1]).expanduser().resolve()
    return None


def _holds_lock(run_dir: Path) -> bool:
    """True when this process holds the run lock (the lock file names our own process)."""
    try:
        if int((run_dir / watchdog.RUN_LOCK_FILE).read_text(encoding="utf-8").strip()) != os.getpid():
            return False
    except (OSError, ValueError):
        return False
    return watchdog.runner_alive(run_dir)


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    run_dir = _run_dir(args)
    if run_dir is None:
        print("The builder needs a run folder. Start it again from the presentation skill.", file=sys.stderr)
        return 2
    own_argv = [sys.executable, str(Path(__file__).resolve()), *args]
    keeper = watchdog.TwinKeeper(run_dir, own_argv)
    stop = threading.Event()

    def watch() -> None:
        wrote = False
        while not stop.is_set():
            if _holds_lock(run_dir):
                if not wrote:
                    try:
                        watchdog.write_runner_pid(run_dir)
                    except OSError:
                        pass
                    wrote = True
                    try:
                        watchdog_first_run.first_run(run_dir, own_argv, python=sys.executable)
                    except Exception as exc:  # noqa: BLE001 -- the run keeps going without the timer
                        print(f"The watchdog step could not set up the reboot timer: "
                              f"{getattr(exc, 'strerror', None) or exc}", file=sys.stderr, flush=True)
                try:
                    keeper.check()
                except OSError:
                    pass
            elif wrote:
                break  # this runner let go of the lock: the run is over or was stopped
            stop.wait(0.2)

    thread = threading.Thread(target=watch, daemon=True, name="watchdog-keeper")
    thread.start()
    try:
        return door.main(args)
    finally:
        stop.set()


if __name__ == "__main__":
    sys.exit(main())
