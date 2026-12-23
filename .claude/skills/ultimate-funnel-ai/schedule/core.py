"""N03: one scheduled job, only on the person's current N02 yes that names the times.

`ask` writes the N02 question; `register` writes the machine's own job (a launch agent file on a Mac,
a systemd user timer on Linux); `report` says where things stand ("checks run when you ask" when there is
no schedule or no supported scheduler); `remove` takes away exactly what was registered; `take_back`
takes the person's yes back and removes the job. Paired mode (Command Center present) steps aside.
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import sys
from pathlib import Path

from owner import approvals, local, shapes
from . import jobs
from . import times as schedule_times

ASK_LINE = "checks run when you ask"
LEASE_NAME = "ufa-schedule-runner"
CLI_PATH = Path(__file__).resolve().with_name("cli.py")
STATE_FILE = "registered.json"

STEPPED_ASIDE = ("The schedule is run by Command Center's job (F52). This install is paired, so nothing "
                 "is registered, removed or run here.")


def _step_aside(data_dir):
    settings = local.paired(data_dir)
    if settings is not None:
        line = STEPPED_ASIDE
        if settings.get("command_center_url"):
            line += " Command Center: " + settings["command_center_url"]
        raise shapes.SteppedAside(line)


def _clock(now):
    return now or local.utcnow


def _at(now):
    return local.time_text(_clock(now)())


def schedule_dir(data_dir):
    return local.data_dir(data_dir) / "schedule"


def state_path(data_dir):
    return schedule_dir(data_dir) / STATE_FILE


def read_state(data_dir):
    data = local.read_json(state_path(data_dir), {})
    return data if isinstance(data, dict) else {}


def write_state(data_dir, state):
    path = state_path(data_dir)
    if state:
        local.atomic_write_json(path, state)
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        try:
            (schedule_dir(data_dir) / ".state.lock").unlink()
        except FileNotFoundError:
            pass


@contextlib.contextmanager
def state_lock(data_dir):
    """One writer at a time for the small state file, across processes where fcntl exists."""
    path = schedule_dir(data_dir) / ".state.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:  # Windows: no scheduler is supported there, and nothing here runs
        yield
        return
    with open(path, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


# ---- asking the person (through N02's one yes) ----------------------------------------------------
def ask(client_id, location_id, run_id, *, expires_at, times=None, data_dir=None,
        now=local.utcnow, owner_id=None):
    """Write one pending N02 request whose object id names the times; nothing runs until the yes."""
    _step_aside(data_dir)
    shapes.names_client(client_id)
    clock = _clock(now)
    value = schedule_times.check_times(times)
    object_id = schedule_times.encode_times(value)
    request = {
        "kind": "automation_write",
        "action": "schedule.register",
        "object": {"kind": "job", "id": object_id},
        "plan": ("Run scheduled checks on a clock while this machine is on: "
                 + schedule_times.describe_times(value) + "."),
        "audience": "This machine's owner (claude-nine and 9Router, with no OpenClaw).",
        "amount": None,
        "expires_at": expires_at,
        "undo": "Taking the yes back removes the scheduled job; nothing runs after that.",
    }
    own = approvals.OwnerApprovals(data_dir, now=clock, owner_id=owner_id)
    asked = own.ask(client_id, location_id, run_id, request)
    out = dict(asked)
    out["times"] = value
    out["object_id"] = object_id
    return out


def _yes_times(approval):
    """The times an approved N02 record names, or Refusal when it names none."""
    request = approval.get("request") or {}
    if request.get("kind") != "automation_write" or request.get("action") != "schedule.register":
        raise shapes.Refusal("the yes is not for registering scheduled checks")
    obj = request.get("object") or {}
    if obj.get("kind") != "job":
        raise shapes.Refusal("the yes names no scheduled job")
    parsed = schedule_times.parse_times_id(obj.get("id"))
    if parsed is None:
        raise shapes.Refusal("the yes does not name the times; no job was registered")
    return parsed


# ---- one registered job ---------------------------------------------------------------------------
def _record_files(files):
    entries = []
    for entry in files["files"]:
        if entry["kind"] == "file":
            entries.append({"kind": "file", "path": str(entry["path"]),
                            "sha256": jobs.digest_text(entry["text"])})
        else:
            entries.append({"kind": "symlink", "path": str(entry["path"]), "target": entry["target"]})
    return entries


def _write_files(files):
    written = []
    try:
        for entry in files["files"]:
            path = Path(entry["path"])
            if entry["kind"] == "file":
                path.parent.mkdir(parents=True, exist_ok=True)
                local.atomic_write_text(path, entry["text"])
                written.append(str(path))
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.is_symlink():
                    if os.readlink(path) != entry["target"]:
                        raise shapes.Refusal(f"another link is at the job's link path ({path.name}); nothing was written")
                    path.unlink()
                elif path.exists():
                    raise shapes.Refusal(f"another file is at the job's link path ({path.name}); nothing was written")
                os.symlink(entry["target"], path)
                written.append(str(path))
    except BaseException:
        for name in written:
            try:
                Path(name).unlink()
            except OSError:
                pass
        raise
    return written


def _unlink_record(record):
    """Take away exactly the files this registration wrote; never another file."""
    removed, kept = [], []
    for entry in record.get("files") or []:
        path = Path(entry["path"])
        if entry["kind"] == "symlink":
            if path.is_symlink():
                if os.readlink(path) == entry.get("target"):
                    path.unlink()
                    removed.append(str(path))
                else:
                    kept.append(str(path))
            continue
        if not path.is_file():
            continue
        if entry.get("sha256") and _sha256_file(path) != entry["sha256"]:
            kept.append(str(path))
            continue
        path.unlink()
        removed.append(str(path))
    return removed, kept


def _files_present(record):
    for entry in record.get("files") or []:
        path = Path(entry["path"])
        if entry["kind"] == "symlink":
            if not path.is_symlink() or os.readlink(path) != entry.get("target"):
                return False
        elif not path.is_file() or _sha256_file(path) != entry.get("sha256"):
            return False
    return True


def _same_registration(record, approval_id, platform, files):
    if not record or record.get("approval_id") != approval_id or record.get("platform") != platform:
        return False
    expected = _record_files(files)
    return record.get("files") == expected


def register(client_id, approval_id, *, home=None, data_dir=None, platform_name=None,
             tick_script=None, python=None, now=local.utcnow, owner_id=None):
    """Register one job with the machine's own scheduler, only on a current N02 yes naming the times."""
    _step_aside(data_dir)
    shapes.names_client(client_id)
    clock = _clock(now)
    own = approvals.OwnerApprovals(data_dir, now=clock, owner_id=owner_id)
    approval = own.read(client_id, approval_id)
    if approval is None:
        raise shapes.Refusal("there is no such approval for this client; no job was registered")
    if approval["status"] != "approved":
        raise shapes.Refusal(
            f"the person's yes is {approval['status']}, so no job was registered; nothing runs on a clock")
    when = _yes_times(approval)
    platform = platform_name or sys.platform
    scheduler = jobs.scheduler_for(platform)
    if scheduler is None:
        return {"registered": False, "scheduler": None, "platform": platform, "times": when,
                "line": jobs.unsupported_line(platform)}
    home_path = Path(home).expanduser() if home is not None else Path.home()
    folder = local.data_dir(data_dir)
    tick = str(tick_script) if tick_script else (os.environ.get("UFA_TICK_SCRIPT", "").strip() or None)
    python_bin = str(python) if python else (sys.executable or "python3")
    files = jobs.job_files(platform, home=home_path, data_dir=folder, client_id=client_id,
                           python=python_bin, cli_path=str(CLI_PATH), tick_script=tick,
                           health_check_minutes=when["health_check_minutes"])
    jobs.check_job_text(files["files"])

    with state_lock(folder):
        state = read_state(folder)
        existing = state.get(client_id)
        reused = bool(existing) and _same_registration(existing, approval_id, platform, files) \
            and _files_present(existing)
        if not reused:
            if existing:
                _unlink_record(existing)
            removed = _write_files(files)
            record = {
                "client_id": client_id, "approval_id": approval_id,
                "location_id": approval["location_id"], "run_id": approval["run_id"],
                "times": when, "platform": platform, "scheduler": scheduler,
                "label": files["label"], "home": str(home_path), "data_dir": str(folder),
                "tick_script": tick, "python": python_bin,
                "files": _record_files(files), "registered_at": _at(now),
                "last_run_at": None, "last_window_ts": None, "missed_windows": 0,
                "run_count": 0, "runs": [],
            }
            state[client_id] = record
            write_state(folder, state)
        else:
            removed = [entry["path"] for entry in existing.get("files") or []]
            record = existing

    start_line = jobs.start_line(record)
    line = (f"Registered one {scheduler} job for {client_id}: {', '.join(removed)}. "
            f"It runs only while this machine is on, on the times the person approved: "
            f"{schedule_times.describe_times(record['times'])}.\n"
            f"To start it now, paste this one line into your own terminal:\n{start_line}\n"
            "Otherwise it starts at the next login.")
    return {"registered": True, "reused": reused, "client_id": client_id,
            "scheduler": scheduler, "platform": platform, "label": record["label"],
            "files": [entry["path"] for entry in record["files"]], "times": record["times"],
            "start_line": start_line, "line": line}


def _stop_text(stop_line):
    return f"\nIf it has started, paste this one line into your own terminal to stop it too:\n{stop_line}"


def remove(client_id, *, data_dir=None):
    """Take away exactly what was registered for this client: the recorded files and nothing else."""
    _step_aside(data_dir)
    shapes.names_client(client_id)
    folder = local.data_dir(data_dir)
    with state_lock(folder):
        state = read_state(folder)
        record = state.pop(client_id, None)
        if record is None:
            return {"removed": [], "kept": [], "client_id": client_id, "stop_line": None,
                    "line": f"Nothing was registered for {client_id}; nothing was removed."}
        removed, kept = _unlink_record(record)
        write_state(folder, state)
    line = f"Removed the one registered job for {client_id}: {', '.join(removed) or 'nothing'}"
    if kept:
        line += f". Left alone because their content no longer matched: {', '.join(kept)}"
    stop_line = jobs.stop_line(record)
    return {"removed": removed, "kept": kept, "client_id": client_id, "stop_line": stop_line,
            "line": line + "." + _stop_text(stop_line)}


def take_back(client_id, approval_id, *, data_dir=None, reason=None, now=local.utcnow, owner_id=None):
    """The person takes the yes back (through N02), and its job is removed with it."""
    _step_aside(data_dir)
    shapes.names_client(client_id)
    own = approvals.OwnerApprovals(data_dir, now=_clock(now), owner_id=owner_id)
    revoked = own.revoke(approval_id, client_id=client_id, reason=reason)
    folder = local.data_dir(data_dir)
    removed, kept, still_registered, stop_line = [], [], False, None
    with state_lock(folder):
        state = read_state(folder)
        record = state.get(client_id)
        if record is not None and record.get("approval_id") == approval_id:
            state.pop(client_id, None)
            removed, kept = _unlink_record(record)
            stop_line = jobs.stop_line(record)
            write_state(folder, state)
        still_registered = state.get(client_id) is not None
    line = (f"The yes {approval_id} is {revoked['status']}. "
            + (f"Removed its job: {', '.join(removed)}. " if removed else "No job was registered for it. ")
            + ("Another registered job is still in place for this client." if still_registered
               else f"Nothing runs on a clock now: {ASK_LINE}.")
            + (_stop_text(stop_line) if stop_line else ""))
    return {"revoked": revoked, "removed": removed, "kept": kept, "stop_line": stop_line, "line": line}


def _check_files(record):
    return _files_present(record)


def report(client_id, *, data_dir=None, platform_name=None, now=local.utcnow, owner_id=None):
    """Where the schedule stands for this client, and the honest line when there is none."""
    _step_aside(data_dir)
    shapes.names_client(client_id)
    platform = platform_name or sys.platform
    scheduler = jobs.scheduler_for(platform)
    if scheduler is None:
        return {"registered": False, "scheduler": None, "platform": platform,
                "line": jobs.unsupported_line(platform)}
    folder = local.data_dir(data_dir)
    clock = _clock(now)
    with state_lock(folder):
        state = read_state(folder)
        record = state.get(client_id)
        if record is None:
            return {"registered": False, "scheduler": scheduler, "platform": platform,
                    "line": f"No schedule is registered, so {ASK_LINE}."}
        own = approvals.OwnerApprovals(folder, now=clock, owner_id=owner_id)
        approval = own.read(client_id, record.get("approval_id"))
        gone = approval is None or approval["status"] != "approved"
        if gone:
            state.pop(client_id, None)
            removed, _ = _unlink_record(record)
            write_state(folder, state)
            why = "there is no such approval" if approval is None else f"the yes is {approval['status']}"
            return {"registered": False, "removed": removed, "scheduler": scheduler, "platform": platform,
                    "line": f"The registered job was removed because {why}, so {ASK_LINE}."}
        if not _check_files(record):
            state.pop(client_id, None)
            _unlink_record(record)
            write_state(folder, state)
            return {"registered": False, "removed": [], "scheduler": scheduler, "platform": platform,
                    "line": f"The registered job files were missing, so nothing is scheduled and {ASK_LINE}."}
    last = record.get("last_run_at")
    line = (f"One {record['scheduler']} job is registered{'' if last else ', not started yet,'} for {client_id} "
            f"with the times the person approved "
            f"({schedule_times.describe_times(record['times'])}); it runs only while this machine is on. "
            f"Last run: {last or 'has not run yet'}.")
    return {"registered": True, "scheduler": record["scheduler"], "platform": platform,
            "label": record["label"], "times": record["times"],
            "files": [entry["path"] for entry in record["files"]],
            "approval_id": record["approval_id"], "last_run_at": last,
            "run_count": record.get("run_count", 0), "missed_windows": record.get("missed_windows", 0),
            "line": line}
