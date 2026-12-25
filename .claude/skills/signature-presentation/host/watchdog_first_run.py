"""The 999 skill's first-run watchdog step: start the twin and install the reboot net (U9b).

The watchdog itself is vendored from onboarding (`scripts/runner/watchdog.py`, U9a). This
999-only module wires it to the skill: the first time a run starts, the skill

  * installs the computer's own timer for that run (the second net after a restart):
    launchd on a Mac, a systemd user timer or a crontab line on Linux. Docker is not
    wired here (UNDETERMINED, owner's call); on a computer with no timer the twin still
    covers crashes while the computer is on;
  * starts the twin program beside the runner. The twin checks the runner every second and
    starts it again within 60 seconds when it is gone; the runner's own keeper
    (`host/runner_999.py`) checks the twin every 60 seconds and starts it again when gone.

Every command the timer runs carries the same `--runner-json` runner command as the first
start, so a reboot brings back the 999 runner with its router address and host, not the
plain `runner.runner`.

Nothing here needs the network, a key, or a paid call. The launchd timer is written to
`~/Library/LaunchAgents` and starts working at the next login (the reboot net); the twin
covers the current session. On Linux, the systemd user unit files are written and enabled
with the usual `timers.target.wants` link; when systemd is absent a crontab line is added.
"""
from __future__ import annotations

import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

HOST_DIR = Path(__file__).resolve().parent
SKILL_DIR = HOST_DIR.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
RUNNER_ENTRY = HOST_DIR / "runner_999.py"
NET_FILE = "watchdog-net.json"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from runner import watchdog  # noqa: E402
from runner.run_folder import save as _save_file  # noqa: E402


def _runner_json(runner_argv: Sequence[str]) -> str:
    return json.dumps([str(part) for part in runner_argv])


def launcher_platform(platform: Optional[str] = None,
                      which: Optional[Callable[[str], Optional[str]]] = None) -> Optional[str]:
    """Which reboot timer this computer has: mac, systemd, cron, or None (no timer set up)."""
    name = str(platform or sys.platform).lower()
    finder = which or shutil.which
    if name.startswith("darwin") or name == "mac":
        return "mac"
    if name.startswith("linux"):
        return "systemd" if finder("systemctl") else "cron"
    return None


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.part")
    part.write_text(text, encoding="utf-8")
    os.replace(part, path)


def _launchd_text(run_dir: Path, runner_argv: Sequence[str], python: str, scripts_dir: Path,
                  path_value: Optional[str]) -> str:
    """The Mac launchd plist for one run, with the 999 runner command in the ensure call."""
    log_path = run_dir / "watchdog.launchd.log"
    data = {
        "Label": f"com.blackceo.presentation-runner-watchdog.{watchdog._run_id(run_dir)}",
        "ProgramArguments": [python, "-m", "runner.watchdog", "ensure", "--run-dir", str(run_dir),
                             "--runner-json", _runner_json(runner_argv)],
        "WorkingDirectory": str(scripts_dir),
        "EnvironmentVariables": {"PATH": path_value or os.environ.get("PATH") or watchdog.DEFAULT_PATH},
        "StartInterval": watchdog.CHECK_SECONDS,
        "RunAtLoad": True,
        "StandardOutPath": str(log_path),
        "StandardErrorPath": str(log_path),
    }
    return plistlib.dumps(data, fmt=plistlib.FMT_XML).decode("utf-8")


def _systemd_files(run_dir: Path, runner_argv: Sequence[str], python: str,
                   scripts_dir: Path) -> Dict[str, str]:
    """Per-run systemd user service and timer, with the 999 runner command in ExecStart."""
    rendered = watchdog.render_systemd(run_dir, python=python, scripts_dir=scripts_dir)
    base = f"presentation-runner-watchdog-{watchdog._run_id(run_dir)}"
    extra = " --runner-json " + shlex.quote(_runner_json(runner_argv)).replace("%", "%%")
    lines = [line + extra if line.startswith("ExecStart=") else line
             for line in rendered["presentation-runner-watchdog.service"].splitlines()]
    return {
        f"{base}.service": "\n".join(lines) + "\n",
        f"{base}.timer": rendered["presentation-runner-watchdog.timer"],
    }


def _cron_line(run_dir: Path, runner_argv: Sequence[str], python: str,
               scripts_dir: Path) -> str:
    """One crontab line, once a minute, with the 999 runner command."""
    line = watchdog.render_crontab(run_dir, python=python, scripts_dir=scripts_dir).rstrip("\n")
    extra = " --runner-json " + shlex.quote(_runner_json(runner_argv)).replace("%", "\\%")
    if " >> " in line:
        head, tail = line.split(" >> ", 1)
        line = head + extra + " >> " + tail
    else:
        line = line + extra
    return line + "\n"


def install_reboot_net(run_dir: Any, runner_argv: Sequence[str], *, home: Optional[Any] = None,
                       platform: Optional[str] = None, python: Optional[str] = None,
                       scripts_dir: Optional[Any] = None, path_value: Optional[str] = None,
                       run: Optional[Callable[..., Any]] = None,
                       which: Optional[Callable[[str], Optional[str]]] = None) -> Dict[str, Any]:
    """Install this computer's timer for one run. Returns plain facts, never a home path."""
    run_dir = Path(run_dir).resolve()
    argv = [str(part) for part in runner_argv]
    home_dir = Path(home) if home is not None else Path.home()
    py = str(python or sys.executable)
    scripts = Path(scripts_dir or SCRIPTS_DIR)
    kind = launcher_platform(platform, which)
    if kind is None:
        return {"platform": None, "installed": False, "files": [], "label": None,
                "reason": "No reboot timer is set up on this computer. The twin still covers crashes while it is on."}

    if kind == "mac":
        text = _launchd_text(run_dir, argv, py, scripts, path_value)
        data = plistlib.loads(text.encode("utf-8"), fmt=plistlib.FMT_XML)
        label = str(data["Label"])
        filename = f"{label}.plist"
        _write(home_dir / "Library" / "LaunchAgents" / filename, text)
        return {"platform": "mac", "installed": True, "files": [filename], "label": label,
                "reason": "The Mac timer is set up and starts at the next login."}

    if kind == "systemd":
        files = _systemd_files(run_dir, argv, py, scripts)
        user_dir = home_dir / ".config" / "systemd" / "user"
        for name, body in files.items():
            _write(user_dir / name, body)
        timer = next(name for name in files if name.endswith(".timer"))
        wants = user_dir / "timers.target.wants"
        wants.mkdir(parents=True, exist_ok=True)
        link = wants / timer
        try:
            if link.is_symlink() or link.exists():
                link.unlink()
            link.symlink_to(Path("..") / timer)
        except OSError:
            pass
        return {"platform": "systemd", "installed": True, "files": sorted(files),
                "label": timer[:-len(".timer")],
                "reason": "The systemd user timer is set up and starts at the next login."}

    line = _cron_line(run_dir, argv, py, scripts)
    runner = run or subprocess.run
    try:
        listed = runner(["crontab", "-l"], capture_output=True, text=True)
        current = listed.stdout if getattr(listed, "returncode", 1) == 0 else ""
    except OSError:
        current = ""
    existing = current.splitlines()
    if line.rstrip("\n") not in existing:
        body = current if (not current or current.endswith("\n")) else current + "\n"
        try:
            added = runner(["crontab", "-"], input=body + line, text=True, capture_output=True)
        except OSError:
            return {"platform": "cron", "installed": False, "files": [], "label": None,
                    "reason": "The crontab could not be updated."}
        if getattr(added, "returncode", 1) != 0:
            return {"platform": "cron", "installed": False, "files": [], "label": None,
                    "reason": "The crontab could not be updated."}
    return {"platform": "cron", "installed": True, "files": ["crontab"], "label": "crontab",
            "reason": "The crontab line is set up and runs once a minute."}


def first_run(run_dir: Any, runner_argv: Sequence[str], *, home: Optional[Any] = None,
              platform: Optional[str] = None, python: Optional[str] = None,
              scripts_dir: Optional[Any] = None, path_value: Optional[str] = None,
              run: Optional[Callable[..., Any]] = None,
              which: Optional[Callable[[str], Optional[str]]] = None,
              check_seconds: Optional[float] = None,
              start_twin_now: bool = True) -> Dict[str, Any]:
    """The skill's first-run step for one run: install the net, start the twin, record it."""
    root = Path(run_dir).resolve()
    argv = [str(part) for part in runner_argv]
    if watchdog._is_terminal(root) or watchdog._stop_decided(root):
        return {"net": {"platform": launcher_platform(platform, which), "installed": False,
                        "files": [], "label": None, "reason": "The run is already finished."},
                "twin": "done"}
    try:
        net = install_reboot_net(root, argv, home=home, platform=platform, python=python,
                                 scripts_dir=scripts_dir, path_value=path_value, run=run, which=which)
    except OSError:
        net = {"platform": launcher_platform(platform, which), "installed": False, "files": [],
               "label": None, "reason": "The computer's reboot timer could not be set up."}
    twin = "alive"
    if start_twin_now and not watchdog.twin_alive(root):
        proc = watchdog.start_twin(root, runner_argv=argv, python=python or sys.executable,
                                   check_seconds=check_seconds)
        if proc is not None:
            twin = "started"
    record = {"platform": net.get("platform"), "installed": bool(net.get("installed")),
              "label": net.get("label"), "files": list(net.get("files") or []),
              "runner": argv, "twin": twin,
              "at": datetime.now().astimezone().isoformat(timespec="seconds")}
    try:
        _save_file(root, NET_FILE, json.dumps(record, indent=1))
    except OSError:
        pass
    return {"net": net, "twin": twin, "record": record}
