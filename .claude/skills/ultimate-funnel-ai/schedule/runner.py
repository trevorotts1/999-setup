"""The scheduled run: F50's tick with no model, under the one-writer lease, time recorded, catch-up once.

One window is one aligned step of `health_check_minutes` (the same slots F50's `times.next_slot` uses).
When several windows were missed while the machine was off, the next run calls the tick once, records
how many windows it caught up, and moves the window marker to the present so the same window is never
replayed many times. The one-writer lease has the frozen `lease` shape and F04's rules (taken again to
renew, epoch raised on takeover or after it ran out); a real F04 store can be passed as `leases`.
"""
from __future__ import annotations

import contextlib
import copy
import os
import subprocess
import sys
import uuid
from datetime import timedelta
from pathlib import Path

from owner import approvals, local, shapes
from schedule import core, jobs, times as schedule_times

LEASE_SECONDS = 600


def check_lease(value):
    """The frozen `lease` shape; raises Refusal on anything else."""
    keys = {"client_id", "name", "holder", "epoch", "until"}
    if not isinstance(value, dict) or set(value) != keys:
        raise shapes.Refusal("lease: must be the five lease fields exactly")
    for field in ("client_id", "name", "holder"):
        if not isinstance(value[field], str) or not shapes.ID_RE.match(value[field]):
            raise shapes.Refusal(f"lease: {field} is not a valid id")
    if not isinstance(value["epoch"], int) or isinstance(value["epoch"], bool) or value["epoch"] < 1:
        raise shapes.Refusal("lease: epoch must be a whole number of 1 or more")
    if not isinstance(value["until"], str) or not shapes.TIME_RE.match(value["until"]):
        raise shapes.Refusal("lease: until must be a UTC time")
    return value


class LocalLeases:
    """F04's one-writer lease kept in a plain file under the install's own data folder.

    Implements the frozen `Leases` interface (`take_lease`, `give_back`) with the same rules as F04's
    store: the same holder renews its epoch, another holder gets None while it has not run out, an
    expired or taken-over lease raises the epoch, and giving it back expires it at once.
    """

    def __init__(self, data_dir=None, *, now=local.utcnow):
        self.folder = core.schedule_dir(data_dir) / "leases"
        self.now = now

    def _path(self, client_id, name):
        safe = lambda text: "".join(ch if ch.isalnum() or ch in "_-" else "-" for ch in text)[:60]
        return self.folder / f"{safe(client_id)}.{safe(name)}.json"

    @contextlib.contextmanager
    def _lock(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            import fcntl
        except ImportError:
            yield
            return
        with open(str(path) + ".lock", "a+", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def take_lease(self, client_id, name, holder, seconds):
        shapes.names_client(client_id)
        for field, value in (("name", name), ("holder", holder)):
            if not isinstance(value, str) or not shapes.ID_RE.match(value):
                raise shapes.Refusal(f"lease {field} is not a valid id")
        if not isinstance(seconds, int) or isinstance(seconds, bool) or seconds < 1:
            raise shapes.Refusal("lease seconds must be a whole number of 1 or more")
        now = self.now()
        now_text, until_text = local.time_text(now), local.time_text(now + timedelta(seconds=seconds))
        path = self._path(client_id, name)
        with self._lock(path):
            old = local.read_json(path)
            epoch = 1
            if isinstance(old, dict) and old.get("client_id") == client_id and old.get("name") == name \
                    and isinstance(old.get("epoch"), int):
                if old.get("holder") != holder and str(old.get("until", "")) > now_text:
                    return None
                epoch = old["epoch"] + (1 if old.get("holder") != holder or str(old.get("until", "")) <= now_text else 0)
            lease = check_lease({"client_id": client_id, "name": name, "holder": holder,
                                 "epoch": epoch, "until": until_text})
            local.atomic_write_json(path, lease)
            return lease

    def give_back(self, lease):
        lease = check_lease(lease)
        path = self._path(lease["client_id"], lease["name"])
        now_text = local.time_text(self.now())
        with self._lock(path):
            old = local.read_json(path)
            if isinstance(old, dict) and (old.get("holder"), old.get("epoch")) == (lease["holder"], lease["epoch"]) \
                    and str(old.get("until", "")) > now_text:
                local.atomic_write_json(path, dict(old, until=now_text))


def _window(ts, step):
    return (int(ts) // step) * step


def _tick_argv(python_bin, tick_script, client_id):
    """The tick is called with the client and nothing else: no model, route or key is passed."""
    return [str(python_bin), str(tick_script), "--client", client_id]


def _call_tick(argv, timeout_seconds):
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout_seconds)
        return done.returncode, None
    except subprocess.TimeoutExpired:
        return None, "the tick ran past its time limit"
    except OSError:
        return None, "the tick script could not be started"


def _reconcile_yes(folder, client_id, record, clock):
    """The record's approval is current, or the registration and its files are removed here."""
    own = approvals.OwnerApprovals(folder, now=clock)
    approval = own.read(client_id, record.get("approval_id"))
    if approval is None or approval["status"] != "approved":
        why = "there is no such approval" if approval is None else f"the yes is {approval['status']}"
        removed, _ = core._unlink_record(record)
        return None, f"The registered job was removed because {why}, so {core.ASK_LINE}.", removed
    return approval, None, []


def run_once(client_id, *, data_dir=None, platform_name=None, tick_script=None, python=None,
             leases=None, now=local.utcnow, timeout_seconds=300, lease_seconds=LEASE_SECONDS):
    """One scheduled wake: catch up once if windows were missed, tick under the lease, record the time."""
    core._step_aside(data_dir)
    shapes.names_client(client_id)
    clock = core._clock(now)
    platform = platform_name or sys.platform
    scheduler = jobs.scheduler_for(platform)
    if scheduler is None:
        return {"ran": False, "reason": "no_supported_scheduler", "line": jobs.unsupported_line(platform)}
    folder = local.data_dir(data_dir)
    with core.state_lock(folder):
        state = core.read_state(folder)
        record = state.get(client_id)
        if record is None:
            return {"ran": False, "reason": "no_schedule",
                    "line": f"No schedule is registered, so {core.ASK_LINE}."}
        approval, gone_line, removed = _reconcile_yes(folder, client_id, record, clock)
        if approval is None:
            state.pop(client_id, None)
            core.write_state(folder, state)
            return {"ran": False, "reason": "yes_gone", "removed": removed, "line": gone_line}
        snapshot = copy.deepcopy(record)

    step = int(snapshot["times"]["health_check_minutes"]) * 60
    moment = clock()
    window_ts = _window(moment.timestamp(), step)
    if snapshot.get("last_window_ts") is not None:
        base = int(snapshot["last_window_ts"])
    else:
        registered_ts = schedule_times.parse_time_text(snapshot["registered_at"]).timestamp()
        base = _window(registered_ts, step)
    if window_ts <= base:
        return {"ran": False, "reason": "not_due", "window_at": schedule_times.window_text(window_ts),
                "last_window_at": schedule_times.window_text(base) if snapshot.get("last_window_ts") is not None else None,
                "line": f"Not due: the window at {schedule_times.window_text(window_ts)} is already covered."}
    missed = max(0, (window_ts - base) // step - 1)

    leases = leases if leases is not None else LocalLeases(folder, now=clock)
    holder = "run-" + uuid.uuid4().hex[:12]
    lease = leases.take_lease(client_id, core.LEASE_NAME, holder, lease_seconds)
    if lease is None:
        return {"ran": False, "reason": "lease_held",
                "line": "Another scheduled run holds the one-writer lease for this client; this run did nothing."}
    try:
        # Under the lease the state is read again: a run that just finished has moved the window on.
        with core.state_lock(folder):
            fresh = core.read_state(folder).get(client_id)
            if fresh is None or fresh.get("approval_id") != snapshot["approval_id"]:
                return {"ran": False, "reason": "removed",
                        "line": "The schedule was removed before this run began; nothing was run."}
            if fresh.get("last_window_ts") is not None and int(fresh["last_window_ts"]) >= window_ts:
                return {"ran": False, "reason": "not_due", "window_at": schedule_times.window_text(window_ts),
                        "last_window_at": schedule_times.window_text(int(fresh["last_window_ts"])),
                        "line": f"Not due: the window at {schedule_times.window_text(window_ts)} is already covered."}
            approval, gone_line, removed = _reconcile_yes(folder, client_id, fresh, clock)
            if approval is None:
                state = core.read_state(folder)
                state.pop(client_id, None)
                core.write_state(folder, state)
                return {"ran": False, "reason": "yes_gone", "removed": removed, "line": gone_line}

        script = tick_script or fresh.get("tick_script") or os.environ.get("UFA_TICK_SCRIPT", "").strip() or None
        python_bin = python or fresh.get("python") or sys.executable or "python3"
        if script is None:
            exit_code, failure = None, "no tick script is configured"
        else:
            exit_code, failure = _call_tick(_tick_argv(python_bin, script, client_id), timeout_seconds)
        result = "ok" if exit_code == 0 else "failed"

        again = leases.take_lease(client_id, core.LEASE_NAME, holder, lease_seconds)
        if again is None or again["epoch"] != lease["epoch"]:
            return {"ran": False, "reason": "lease_lost",
                    "line": "Another worker took the one-writer lease while the tick ran; its record counts, not this one."}
        lease = again

        ran_at = local.time_text(clock())
        window_text = schedule_times.window_text(window_ts)
        entry = {"ran_at": ran_at, "window_at": window_text, "missed_windows": missed,
                 "result": result, "exit_code": exit_code}
        with core.state_lock(folder):
            state = core.read_state(folder)
            current = state.get(client_id)
            if current is not None and current.get("approval_id") == snapshot["approval_id"]:
                runs = list(current.get("runs") or [])
                runs.append(entry)
                current.update(last_run_at=ran_at, last_window_ts=window_ts, last_result=result,
                               last_exit_code=exit_code, missed_windows=int(current.get("missed_windows") or 0) + missed,
                               run_count=int(current.get("run_count") or 0) + 1, runs=runs[-20:])
                state[client_id] = current
                core.write_state(folder, state)
        if result == "ok":
            line = f"Ran the checks at {ran_at} (tick exited 0)."
            if missed:
                line += f" Caught up once after {missed} missed window(s); they are not replayed again."
        else:
            line = (f"The tick failed at {ran_at} (exit {exit_code})."
                    + (f" {failure}." if failure else "")
                    + (" Caught up once; missed windows are not replayed again." if missed else ""))
        return {"ran": True, "client_id": client_id, "ran_at": ran_at, "window_at": window_text,
                "missed_windows": missed, "caught_up_once": missed > 0, "result": result,
                "exit_code": exit_code, "line": line}
    finally:
        leases.give_back(lease)
