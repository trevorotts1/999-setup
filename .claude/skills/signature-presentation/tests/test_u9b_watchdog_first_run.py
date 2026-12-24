"""U9b: the 999 skill's first-run watchdog step (AT4, AT58), offline with fake providers.

Run from the top of the repository:
    python3 -m pytest .claude/skills/signature-presentation/tests

The twin and the restart-loop guard are U9a's (`scripts/runner/watchdog.py`, vendored in
this copy). These tests prove the 999 first-run step wires them: the reboot timer files
carry the 999 runner command, the twin is started beside the runner, twenty hard kills in
one run each get a new live runner inside 60 seconds with every piece done once, and three
crashes at start open one crash_loop decision, slow restarts to one per ten minutes, and
close on the first restart that makes progress.
"""
from __future__ import annotations

import json
import os
import plistlib
import random
import shlex
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPTS = SKILL / "scripts"
HOST = SKILL / "host"
U9A = SCRIPTS / "runner" / "tests" / "U9a"
sys.path[:0] = [str(HERE), str(HOST), str(SCRIPTS), str(U9A)]

import watchdog_first_run as step  # noqa: E402
from helpers import (alive, child_env, make_run, read_pid, state,  # noqa: E402
                     stop_run_processes, wait_until)
from runner import ledger as ledger_module  # noqa: E402
from runner import watchdog  # noqa: E402
from runner.decisions import Decisions  # noqa: E402

FAKE_RUNNER = U9A / "fake_runner.py"
CRASH_RUNNER = U9A / "crash_runner.py"


def runner_pid(run_dir):
    return read_pid(Path(run_dir) / watchdog.RUNNER_PID_FILE)


def wait_new_runner(run_dir, old, timeout):
    return wait_until(
        lambda: (lambda pid: pid if pid and pid != old and alive(pid) else None)(runner_pid(run_dir)),
        timeout, "the twin did not start a new runner in time")


@pytest.fixture
def cleanup():
    runs, procs = [], []
    yield runs, procs
    for proc in procs:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)
    for run_dir in runs:
        stop_run_processes(run_dir)


# --- AT4 -------------------------------------------------------------------------------------

def test_u9b_at4_twenty_hard_kills_restart_within_60_seconds_and_once_only_done(tmp_path, cleanup):
    runs, _ = cleanup
    rng = random.Random(20261224)
    kie = tmp_path / "kie"
    kie.mkdir()
    outline = {
        "slides": 120, "width": 1, "render_s": 0.02, "kie": str(kie),
        "silent_unit": "copy/slide-001", "silence_s": 0.15, "watchdog_check_s": 0.02,
    }
    run_dir = make_run(tmp_path, outline)
    runs.append(run_dir)
    home = tmp_path / "home"
    home.mkdir()
    argv = [sys.executable, str(FAKE_RUNNER), "--run-dir", str(run_dir)]

    # The skill's first-run step: install the Mac reboot timer and start the twin. The twin
    # starts the fake runner and restarts it after every hard kill.
    result = step.first_run(run_dir, argv, home=home, platform="mac",
                            python=sys.executable, check_seconds=0.02)
    assert result["twin"] == "started"
    net = result["net"]
    assert net["installed"] is True and net["platform"] == "mac"
    plist_path = home / "Library" / "LaunchAgents" / f"{net['label']}.plist"
    assert plist_path.is_file()
    plist = plistlib.loads(plist_path.read_bytes(), fmt=plistlib.FMT_XML)
    assert plist["ProgramArguments"][-2:] == ["--runner-json", json.dumps(argv)]
    assert plist["StartInterval"] == 60 and plist["RunAtLoad"] is True
    record = json.loads((run_dir / step.NET_FILE).read_text(encoding="utf-8"))
    assert record["platform"] == "mac" and record["runner"] == argv

    wait_until(lambda: runner_pid(run_dir) and alive(runner_pid(run_dir)), 20,
               "the twin did not start the first runner")
    wait_until(lambda: alive(read_pid(run_dir / watchdog.TWIN_PID_FILE)), 20, "the twin is not alive")

    latencies = []
    done_count = lambda: sum(1 for line in ledger_module.read_lines(run_dir / "ledger.jsonl")
                             if line["event"] == "done")
    wait_until(lambda: done_count() >= 1, 20, "the first runner did not finish one piece")
    for number in range(20):
        assert state(run_dir) not in ("done", "stopped_by_you"), f"the run finished before kill {number + 1}"
        time.sleep(rng.uniform(0.02, 0.08))
        old = runner_pid(run_dir)
        assert old and alive(old) and state(run_dir) not in ("done", "stopped_by_you")
        began = time.monotonic()
        os.kill(old, signal.SIGKILL)
        new = wait_new_runner(run_dir, old, watchdog.CHECK_SECONDS)
        latencies.append(time.monotonic() - began)
        assert new != old
        after = done_count()
        wait_until(lambda: done_count() > after, 60, "the new runner did not make progress")

    assert len(latencies) == 20 and max(latencies) <= 60
    wait_until(lambda: state(run_dir) == "done", 60, "the run did not reach done after 20 kills")

    lines = ledger_module.read_lines(run_dir / "ledger.jsonl")
    done = [line for line in lines if line["event"] == "done"]
    names = [line["unit"] for line in done]
    assert len(names) == len(set(names)) == 121  # 120 pictures and the silent copy unit
    for line in done:
        path = run_dir / line["file"]
        assert path.is_file() and path.stat().st_size > 0
    silent = [line["event"] for line in lines if line.get("unit") == "copy/slide-001"]
    assert silent.count("done") == 1 and silent.count("lost") == 1
    assert silent.index("lost") < silent.index("done")
    units = json.loads((run_dir / "units.json").read_text(encoding="utf-8"))["units"]
    assert len(units) == 121 and all(rec["state"] == "done" for rec in units.values())
    wait_until(lambda: not alive(read_pid(run_dir / watchdog.TWIN_PID_FILE)), 10, "the twin did not stop")


# --- AT58 ------------------------------------------------------------------------------------

def decision_lines(run_dir):
    path = Path(run_dir) / "decisions.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_u9b_at58_three_crashes_open_crash_loop_once_then_backoff_and_progress_closes_it(tmp_path):
    run_dir = make_run(tmp_path, {})
    home = tmp_path / "home"
    home.mkdir()
    counter = tmp_path / "attempts.txt"
    argv = [sys.executable, str(CRASH_RUNNER), "--run-dir", str(run_dir), "--counter", str(counter),
            "--progress-on", "5"]

    net = step.install_reboot_net(run_dir, argv, home=home, platform="mac", python=sys.executable)
    assert net["installed"] is True
    plist = plistlib.loads((home / "Library" / "LaunchAgents" / f"{net['label']}.plist").read_bytes(),
                           fmt=plistlib.FMT_XML)
    assert plist["ProgramArguments"][-2:] == ["--runner-json", json.dumps(argv)]
    assert plist["StartInterval"] == 60 and plist["RunAtLoad"] is True

    initial = subprocess.run(argv, env=child_env(tmp_path), capture_output=True, timeout=20)
    assert initial.returncode == 1 and counter.read_text() == "1"
    now = [datetime(2026, 12, 23, 9, 0).astimezone()]
    supervisor = watchdog.Supervisor(run_dir, runner_argv=argv, clock=lambda: now[0])

    def next_attempt(result, number):
        assert supervisor.tick() == result
        if result == "started":
            wait_until(lambda: counter.exists() and counter.read_text() == str(number), 20,
                       "the next attempt did not start")
            assert supervisor._proc.wait(timeout=20) == 1
        else:
            assert counter.read_text() == str(number)

    next_attempt("started", 2)      # first crash -> restart 1 (crashes at start)
    next_attempt("started", 3)      # second crash -> restart 2 (crashes at start)
    next_attempt("crash_loop", 3)   # third crash -> decision opens and restart waits 10 minutes

    book = Decisions(run_dir)
    opened = book.get("crash_loop", "run")
    assert opened["state"] == "open"
    assert opened["question"] == "I keep having to restart and I am not getting further."
    assert opened["recommended"] == "keep_trying"
    assert [choice["key"] for choice in opened["choices"]] == ["keep_trying", "send_report", "stop"]
    assert [choice["label"] for choice in opened["choices"]] == [
        "Keep trying", "Send the report to support", "Stop"]
    assert opened["blocks"] == []
    opened_lines = [line for line in decision_lines(run_dir)
                    if line["id"] == "crash_loop" and line["state"] == "open"]
    assert len(opened_lines) == 1
    assert supervisor.state["slow"] is True
    due = datetime.fromisoformat(supervisor.state["next_restart_at"])
    assert due == now[0] + timedelta(seconds=watchdog.BACKOFF_SECONDS)

    now[0] += timedelta(seconds=599)
    assert supervisor.tick() == "waiting" and counter.read_text() == "3"

    now[0] += timedelta(seconds=1)
    next_attempt("started", 4)      # restart 3, exactly 10 minutes later, crashes again
    next_attempt("crash_loop", 4)   # still one decision, another 10 minute wait
    rec = book.get("crash_loop", "run")
    assert rec["state"] == "open" and rec["opened_at"] == opened["opened_at"]
    assert len([line for line in decision_lines(run_dir)
                if line["id"] == "crash_loop" and line["state"] == "open"]) == 1

    now[0] += timedelta(seconds=599)
    assert supervisor.tick() == "waiting" and counter.read_text() == "4"

    now[0] += timedelta(seconds=1)
    assert supervisor.tick() == "started"
    wait_until(lambda: counter.exists() and counter.read_text() == "5", 20, "the progress attempt did not start")
    assert supervisor._proc.wait(timeout=20) == 0
    assert state(run_dir) == "done"

    assert supervisor.tick() == "done"
    closed = book.get("crash_loop", "run")
    assert closed["state"] == "answered"
    assert closed["answer"] == "keep_trying" and closed["answered_by"] == "watchdog"
    lines = [line for line in decision_lines(run_dir) if line["id"] == "crash_loop"]
    assert len([line for line in lines if line["state"] == "open"]) == 1
    assert len([line for line in lines if line["state"] == "answered"]) == 1
    assert supervisor.state["crashes"] == 0 and supervisor.state["restarts"] == 0
    assert supervisor.state["slow"] is False
    done = [line for line in ledger_module.read_lines(run_dir / "ledger.jsonl")
            if line.get("unit") == "copy/slide-001" and line["event"] == "done"]
    assert len(done) == 1


# --- the reboot net for each computer and the first-run record --------------------------------

def test_watchdog_timing_constants_are_the_spec_values():
    assert watchdog.CHECK_SECONDS == 60
    assert watchdog.BACKOFF_SECONDS == 600
    assert watchdog.CRASHES_FOR_DECISION == 3


def test_platform_picks_each_computers_timer():
    assert step.launcher_platform("darwin") == "mac"
    assert step.launcher_platform("linux", which=lambda name: "/usr/bin/systemctl") == "systemd"
    assert step.launcher_platform("linux", which=lambda name: None) == "cron"
    assert step.launcher_platform("win32") is None


def test_first_run_leaves_a_stopped_run_alone(tmp_path):
    run_dir = make_run(tmp_path, {}, state="stopped_by_you")
    home = tmp_path / "home"
    result = step.first_run(run_dir, ["runner"], home=home, platform="mac")
    assert result["twin"] == "done" and result["net"]["installed"] is False
    assert not (home / "Library" / "LaunchAgents").exists()


def test_first_run_keeps_the_twin_when_the_timer_cannot_be_written(tmp_path):
    kie = tmp_path / "kie"
    kie.mkdir()
    outline = {"slides": 1, "width": 1, "render_s": 0.02, "kie": str(kie), "watchdog_check_s": 0.02}
    run_dir = make_run(tmp_path, outline)
    not_a_folder = tmp_path / "not a folder"
    not_a_folder.write_text("a file", encoding="utf-8")
    argv = [sys.executable, str(FAKE_RUNNER), "--run-dir", str(run_dir)]
    try:
        result = step.first_run(run_dir, argv, home=not_a_folder, platform="mac",
                                python=sys.executable, check_seconds=0.02)
        assert result["net"]["installed"] is False and result["net"]["reason"]
        assert result["twin"] == "started"
        wait_until(lambda: alive(read_pid(run_dir / watchdog.TWIN_PID_FILE)), 20, "the twin is not alive")
        wait_until(lambda: state(run_dir) == "done", 60, "the run did not finish without the timer")
    finally:
        stop_run_processes(run_dir)


def test_linux_systemd_user_timer_carries_the_runner_command(tmp_path):
    run_dir = tmp_path / "run with spaces"
    run_dir.mkdir()
    (run_dir / "RUN.json").write_text('{"run": "run-7"}', encoding="utf-8")
    argv = ["/usr/bin/python3", "/opt/skill/host/runner_999.py", "--run-dir", str(run_dir),
            "--router", "http://127.0.0.1:9/v1", "--host", "claude-nine"]
    home = tmp_path / "home"
    result = step.install_reboot_net(run_dir, argv, home=home, platform="linux",
                                     python="/usr/bin/python3", scripts_dir=SCRIPTS,
                                     which=lambda name: "/usr/bin/systemctl" if name == "systemctl" else None)
    assert result["installed"] is True and result["platform"] == "systemd"
    base = "presentation-runner-watchdog-" + watchdog._run_id(run_dir)
    unit_dir = home / ".config" / "systemd" / "user"
    service = (unit_dir / f"{base}.service").read_text(encoding="utf-8")
    timer = (unit_dir / f"{base}.timer").read_text(encoding="utf-8")
    exec_line = next(line for line in service.splitlines() if line.startswith("ExecStart="))
    assert shlex.split(exec_line[len("ExecStart="):]) == [
        "/usr/bin/python3", "-m", "runner.watchdog", "ensure", "--run-dir", str(run_dir),
        "--runner-json", json.dumps(argv)]
    assert "OnUnitActiveSec=60s" in timer and "Persistent=true" in timer and "OnBootSec=" in timer
    link = unit_dir / "timers.target.wants" / f"{base}.timer"
    assert link.is_symlink() and os.readlink(link) == f"../{base}.timer"
    assert (unit_dir / f"{base}.timer").is_file()


def test_linux_crontab_fallback_keeps_existing_lines_and_adds_once(tmp_path):
    run_dir = tmp_path / "run with % and spaces"
    run_dir.mkdir()
    (run_dir / "RUN.json").write_text('{"run": "run with % and spaces"}', encoding="utf-8")
    argv = ["/usr/bin/python3", "/opt/skill/host/runner_999.py", "--run-dir", str(run_dir)]
    home = tmp_path / "home"
    state_text = {"text": "0 1 * * * /bin/echo keep\n"}
    installs = []

    def fake_run(cmd, **kwargs):
        if cmd[:2] == ["crontab", "-l"]:
            return SimpleNamespace(returncode=0, stdout=state_text["text"], stderr="")
        if cmd[:2] == ["crontab", "-"]:
            installs.append(kwargs.get("input", ""))
            state_text["text"] = kwargs.get("input", "")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(f"unexpected command {cmd!r}")

    first = step.install_reboot_net(run_dir, argv, home=home, platform="linux",
                                    python="/usr/bin/python3", scripts_dir=SCRIPTS,
                                    which=lambda name: None, run=fake_run)
    assert first["installed"] is True and first["platform"] == "cron"
    lines = state_text["text"].splitlines()
    assert lines[0] == "0 1 * * * /bin/echo keep"
    assert lines[1].startswith("* * * * * ")
    assert " ensure --run-dir " in lines[1] and "--runner-json " in lines[1]
    assert r"\%" in lines[1] and "watchdog.log" in lines[1]
    assert json.dumps(argv).replace("%", r"\%") in lines[1]
    second = step.install_reboot_net(run_dir, argv, home=home, platform="linux",
                                     python="/usr/bin/python3", scripts_dir=SCRIPTS,
                                     which=lambda name: None, run=fake_run)
    assert second["installed"] is True and len(installs) == 1  # no second line


def test_ensure_command_from_the_installed_mac_net_restarts_the_runner_after_a_reboot(tmp_path):
    root = tmp_path / "a run folder with spaces"
    root.mkdir()
    kie = root / "kie"
    kie.mkdir()
    outline = {"slides": 2, "width": 1, "render_s": 0.02, "kie": str(kie), "watchdog_check_s": 0.02}
    run_dir = make_run(root, outline)
    home = tmp_path / "home"
    home.mkdir()
    argv = [sys.executable, str(FAKE_RUNNER), "--run-dir", str(run_dir)]
    net = step.install_reboot_net(run_dir, argv, home=home, platform="mac", python=sys.executable,
                                  path_value=os.environ.get("PATH", "/usr/bin:/bin"))
    assert net["installed"] is True
    plist = plistlib.loads((home / "Library" / "LaunchAgents" / f"{net['label']}.plist").read_bytes(),
                           fmt=plistlib.FMT_XML)
    try:
        done = subprocess.run(plist["ProgramArguments"], cwd=plist["WorkingDirectory"],
                              env=child_env(tmp_path), capture_output=True, timeout=30)
        assert done.returncode == 0, done.stderr
        wait_until(lambda: state(run_dir) == "done", 60, "the runner did not finish after the reboot net")
        wait_until(lambda: not alive(read_pid(run_dir / watchdog.TWIN_PID_FILE)), 10, "the twin did not stop")
    finally:
        stop_run_processes(run_dir)


def test_start_through_the_front_door_installs_the_net_and_starts_the_twin(tmp_path):
    from test_999_front_door import Box, Service

    service = Service()
    box = Box(tmp_path / "box", service)
    (box.skill / "scripts/runner/lanes/test_lane.py").write_text(
        "import time\nfrom runner.unit_api import Unit\n"
        "def work(given):\n    time.sleep(0.4)\n    return given.save('done later')\n"
        "def units(run_dir, asked):\n"
        "    return [Unit('plan/note', 'plan', 'local', 'plan/note.txt', work)]\n",
        encoding="utf-8")
    try:
        box.claude_nine().new_run()
        started = box.start()
        assert started["running"] is True
        launch_dir = box.home / "Library" / "LaunchAgents"
        wait_until(lambda: launch_dir.is_dir() and list(launch_dir.glob("*.plist")), 20,
                   "the Mac reboot timer was not installed")
        plist = plistlib.loads(next(launch_dir.glob("*.plist")).read_bytes(), fmt=plistlib.FMT_XML)
        args = plist["ProgramArguments"]
        assert plist["StartInterval"] == 60 and plist["RunAtLoad"] is True
        assert "--runner-json" in args
        runner_json = json.loads(args[args.index("--runner-json") + 1])
        assert runner_json[1].endswith("runner_999.py") and "--run-dir" in runner_json
        record_path = box.run / "watchdog-net.json"
        wait_until(lambda: record_path.is_file(), 20, "watchdog-net.json was not written")
        record = json.loads(record_path.read_text(encoding="utf-8"))
        assert record["platform"] == "mac" and record["installed"] is True
        wait_until(lambda: alive(read_pid(box.run / watchdog.TWIN_PID_FILE)), 20, "the twin did not start")
        box.wait(lambda: box.state() == "done")
        wait_until(lambda: not alive(read_pid(box.run / watchdog.TWIN_PID_FILE)), 10, "the twin did not stop")
    finally:
        box.kill()
        service.gate.set()
        service.server.shutdown()
        service.server.server_close()
