"""The machine's own scheduler, built as text: a launch agent on a Mac, a systemd user timer on Linux.

Nothing here loads, enables or starts anything: `job_files` only writes the text into the home it is
given (a scratch home in every test), and `remove` unlinks exactly those files again. `start_line` and
`stop_line` are text for the person to paste; no code runs them. A machine with no
supported scheduler (Windows until Trevor says otherwise, decision 51) registers nothing and its report
says "checks run when you ask".
"""
from __future__ import annotations

import hashlib
import plistlib
import re
import shlex
from pathlib import Path

from owner import shapes

LABEL_PREFIX = "com.blackceo.ultimate-funnel-ai.checks"
SYSTEMD_PREFIX = "ufa-checks"

SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(token|password|passwd|secret|api[_-]?key|access[_-]?token|refresh[_-]?token|"
    r"auth[_-]?token|bearer|authorization|cookie)\b\s*[=:]")
OPENCLAW_PATH = re.compile(r"(?i)open" + r"claw")  # split so no job or file carries the folder name itself


def scheduler_for(platform_name):
    """`launchd` on a Mac, `systemd` on a Linux server, None where no scheduler is supported."""
    if platform_name == "darwin":
        return "launchd"
    if platform_name == "linux":
        return "systemd"
    return None


def unsupported_line(platform_name):
    return (f"This machine ({platform_name}) has no supported scheduler, so nothing was registered: "
            "checks run when you ask.")


def _safe_name(client_id):
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "-", client_id)
    if cleaned != client_id:
        cleaned += "-" + hashlib.sha256(client_id.encode("utf-8")).hexdigest()[:8]
    return cleaned[:70]


def job_label(client_id):
    return f"{LABEL_PREFIX}.{_safe_name(client_id)}"


def _program_arguments(python, cli_path, client_id, data_dir, tick_script):
    args = [str(python), str(cli_path), "run", "--client-id", client_id, "--data-dir", str(data_dir)]
    if tick_script:
        args += ["--tick-script", str(tick_script)]
    return args


def _systemd_quote(arg):
    text = str(arg).replace("%", "%%").replace("$", "$$").replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _systemd_on_calendar(minutes):
    return f"*-*-* *:0/{minutes}"


def job_files(platform_name, *, home, data_dir, client_id, python, cli_path, tick_script, health_check_minutes):
    """The files the machine's scheduler reads, as text, and where they go under `home`.

    Returns {"scheduler", "label", "files": [{"kind", "path", "text", "target"?}], "paths": [...]}.
    """
    scheduler = scheduler_for(platform_name)
    if scheduler is None:
        raise shapes.Refusal(unsupported_line(platform_name))
    home = Path(home)
    data_dir = Path(data_dir)
    args = _program_arguments(python, cli_path, client_id, data_dir, tick_script)
    label = job_label(client_id)
    if scheduler == "launchd":
        payload = {
            "Label": label,
            "ProgramArguments": args,
            "StartInterval": int(health_check_minutes) * 60,
            "RunAtLoad": False,
            "ProcessType": "Background",
        }
        text = plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=True).decode("utf-8")
        path = home / "Library" / "LaunchAgents" / f"{label}.plist"
        return {"scheduler": scheduler, "label": label,
                "files": [{"kind": "file", "path": path, "text": text}], "paths": [str(path)]}

    safe = _safe_name(client_id)
    unit_dir = home / ".config" / "systemd" / "user"
    service_name = f"{SYSTEMD_PREFIX}-{safe}.service"
    timer_name = f"{SYSTEMD_PREFIX}-{safe}.timer"
    description = f"Ultimate Funnel AI scheduled checks for {client_id}"
    service_text = "\n".join([
        "[Unit]",
        f"Description={description}",
        "",
        "[Service]",
        "Type=oneshot",
        "ExecStart=" + " ".join(_systemd_quote(arg) for arg in args),
        "",
    ])
    timer_text = "\n".join([
        "[Unit]",
        f"Description={description} (timer)",
        "",
        "[Timer]",
        f"OnCalendar={_systemd_on_calendar(health_check_minutes)}",
        "Persistent=true",
        f"Unit={service_name}",
        "",
        "[Install]",
        "WantedBy=timers.target",
        "",
    ])
    service_path = unit_dir / service_name
    timer_path = unit_dir / timer_name
    wants_link = unit_dir / "timers.target.wants" / timer_name
    return {"scheduler": scheduler, "label": label,
            "files": [
                {"kind": "file", "path": service_path, "text": service_text},
                {"kind": "file", "path": timer_path, "text": timer_text},
                {"kind": "symlink", "path": wants_link, "target": f"../{timer_name}"},
            ],
            "paths": [str(service_path), str(timer_path), str(wants_link)]}


def start_line(record):
    """The one line the person pastes to start a registered job now, instead of at the next login."""
    if record["scheduler"] == "launchd":
        return f"launchctl bootstrap gui/$(id -u) {shlex.quote(record['files'][0]['path'])}"
    return f"systemctl --user daemon-reload && systemctl --user enable --now {_timer_name(record)}"


def stop_line(record):
    """The one line the person pastes to stop a job that has started; its files may already be gone."""
    if record["scheduler"] == "launchd":
        return f"launchctl bootout gui/$(id -u)/{record['label']}"
    return f"systemctl --user disable --now {_timer_name(record)}"


def _timer_name(record):
    return Path(record["files"][-1]["path"]).name  # the last file is the link, named after its timer


def text_problems(text):
    """Reasons a job file may never be written (empty when clean). Never echoes the offending text."""
    problems = []
    if shapes.SECRET_VALUE.search(text) or SECRET_ASSIGNMENT.search(text):
        problems.append("a secret value")
    if OPENCLAW_PATH.search(text):
        problems.append("an OpenClaw path")
    return problems


def check_job_text(files):
    """Refuse the whole registration when any job text or path names a secret or an OpenClaw path."""
    for entry in files:
        parts = [entry.get("text") or "", str(entry.get("path") or ""), str(entry.get("target") or "")]
        problems = text_problems("\n".join(parts))
        if problems:
            raise shapes.Refusal(
                "the job file would name " + " and ".join(problems) + "; nothing was written")


def digest_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
