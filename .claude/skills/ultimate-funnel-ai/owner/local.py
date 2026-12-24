"""Where this install keeps its own files, and small file helpers (standard library only).

The data folder is the 999 install's own folder and never an OpenClaw or Command Center folder:

  $UFA_OWNER_DATA_DIR, else
  macOS    ~/Library/Application Support/BlackCEO/999/ultimate-funnel-ai
  Linux    ${XDG_DATA_HOME:-~/.local/share}/999/ultimate-funnel-ai
  Windows  %LOCALAPPDATA%/BlackCEO/999/ultimate-funnel-ai

Paired mode: when Command Center is present, approvals and the view live there. A paired
install says so with `UFA_OWNER_MODE=paired` (or `UFA_PAIRED=1`) or with `mode.json` in its
own data folder: {"mode": "paired", "command_center_url": "https://..."}. Both commands then
step aside and write nothing.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

DATA_ENV = "UFA_OWNER_DATA_DIR"
MODE_ENV = "UFA_OWNER_MODE"
PAIRED_ENV = "UFA_PAIRED"
CC_URL_ENV = "UFA_COMMAND_CENTER_URL"
OWNER_ID_ENV = "UFA_OWNER_ID"
APP_FOLDER = "ultimate-funnel-ai"
DEFAULT_OWNER_ID = "local-owner"


def utcnow():
    """The present UTC datetime; every function that needs the time takes one of these."""
    return datetime.now(timezone.utc)


def time_text(moment):
    """The one form of a time in every record: UTC, to the second."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def data_dir(explicit=None):
    """The install's own data folder, as a Path. Nothing here names an OpenClaw or Command Center folder."""
    if explicit:
        return Path(str(explicit)).expanduser()
    env = os.environ.get(DATA_ENV, "").strip()
    if env:
        return Path(env).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "BlackCEO" / "999" / APP_FOLDER
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA", "").strip() or str(Path.home() / "AppData" / "Local")
        return Path(base) / "BlackCEO" / "999" / APP_FOLDER
    base = os.environ.get("XDG_DATA_HOME", "").strip() or str(Path.home() / ".local" / "share")
    return Path(base) / "999" / APP_FOLDER


def paired(folder=None):
    """Command Center present: a small settings record, or None for standalone mode."""
    url = os.environ.get(CC_URL_ENV, "").strip()
    mode = os.environ.get(MODE_ENV, "").strip().lower()
    flag = os.environ.get(PAIRED_ENV, "").strip().lower()
    if mode == "paired" or flag in ("1", "true", "yes", "on"):
        return {"mode": "paired", "command_center_url": url or None}
    config = data_dir(folder) / "mode.json"
    if config.is_file():
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict) and str(data.get("mode", "")).strip().lower() == "paired":
            stated = str(data.get("command_center_url") or url or "").strip()
            return {"mode": "paired", "command_center_url": stated or None}
    return None


def stepped_aside_line(settings):
    """What a paired install says instead of asking, deciding or showing anything itself."""
    line = ("Approvals are in Command Center (the approvals inbox), and the campaign view is in "
            "Command Center (the Funnel performance view).")
    if settings.get("command_center_url"):
        line += " Command Center: " + settings["command_center_url"]
    return line + " This install is paired, so nothing is recorded or shown here."


def owner_id():
    """The person at the keyboard, as an opaque local owner id. Never a sign-in or a secret."""
    value = os.environ.get(OWNER_ID_ENV, "").strip()
    return value or DEFAULT_OWNER_ID


def atomic_write_text(path, text):
    """Write a whole file beside its place and swap it in, so no reader sees half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise
    return path


def atomic_write_json(path, value):
    return atomic_write_text(path, json.dumps(value, sort_keys=True, indent=1, ensure_ascii=False) + "\n")


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default
