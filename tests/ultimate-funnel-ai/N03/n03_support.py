"""Shared fixtures and helpers for the N03 tests (standard library only).

Nothing here reads a credential, calls a provider, opens a browser or touches a real home folder.
The names are the made-up ones the frozen examples use (client-a, location-a, run-a).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILL_PARENT = ROOT / ".claude" / "skills" / "ultimate-funnel-ai"
if str(SKILL_PARENT) not in sys.path:
    sys.path.insert(0, str(SKILL_PARENT))

from owner import approvals, local, shapes  # noqa: E402
from schedule import core, jobs, runner, times  # noqa: E402

CLIENT = "client-a"
CLIENT_B = "client-b"
LOCATION = "location-a"
WORKSPACE = "workspace-a"
RUN = "run-a"
T0 = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
EXPIRES = "2030-01-01T00:00:00Z"
OWNER_ID = "local-owner"
CLI = SKILL_PARENT / "schedule" / "cli.py"
SKILL_DIR = SKILL_PARENT / "schedule"
# The fake terminal stands for the person's own window, which is never inside a Claude session.
for _name in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
    os.environ.pop(_name, None)
OWNED_SOURCE_FILES = sorted(SKILL_DIR.glob("*.py")) + [SKILL_DIR / "README.md"]
TEST_FILES = sorted(Path(__file__).resolve().parent.glob("*.py"))


def at(moment):
    """A `now` function for the module under test."""
    return lambda: moment


class FakeTerminal:
    """The person's own terminal inside a test."""

    def __init__(self, answer="yes\n", is_tty=True):
        self._answer = answer
        self.is_tty = is_tty
        self.questions = []

    def answer(self, question):
        self.questions.append(question)
        return self._answer


def files_under(folder):
    folder = Path(folder)
    if not folder.exists():
        return []
    found = []
    for path in folder.rglob("*"):
        if path.is_symlink() or path.is_file():
            found.append(str(path.relative_to(folder)))
    return sorted(found)


def snapshot(folder):
    """Every file and link under a folder, by relative path, for no-write and exact-removal checks."""
    folder = Path(folder)
    if not folder.exists():
        return {}
    out = {}
    for path in folder.rglob("*"):
        rel = str(path.relative_to(folder))
        if path.is_symlink():
            out[rel] = "link:" + os.readlink(path)
        elif path.is_file():
            out[rel] = path.read_bytes()
    return out


def approve(client_id=CLIENT, *, data_dir=None, times=None, expires_at=EXPIRES, now=T0,
            location_id=LOCATION, run_id=RUN, ask_via_cli=None):
    """Ask the one exact question through N03 and say yes at the person's own terminal."""
    asked = core.ask(client_id, location_id, run_id, expires_at=expires_at, times=times,
                     data_dir=data_dir, now=at(now), owner_id=OWNER_ID)
    own = approvals.OwnerApprovals(data_dir, now=at(now), owner_id=OWNER_ID,
                                   terminal=FakeTerminal("yes\n"))
    approved = own.decide(asked["approval_id"], asked["fingerprint"])
    return asked, approved, own


def write_fake_tick(folder, exit_code=0):
    """A stand-in F50 tick script: records its own argv and exits with the configured code."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / "fake_tick.py"
    script.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "here = Path(__file__).resolve().parent\n"
        "row = {'argv': sys.argv[1:], 'exe': sys.executable}\n"
        "with open(here / 'tick-invocations.jsonl', 'a', encoding='utf-8') as handle:\n"
        "    handle.write(json.dumps(row) + '\\n')\n"
        "code = 0\n"
        "exit_file = here / 'tick-exit.txt'\n"
        "if exit_file.exists():\n"
        "    code = int(exit_file.read_text().strip())\n"
        "sys.exit(code)\n",
        encoding="utf-8")
    set_tick_exit(folder, exit_code)
    return script


def set_tick_exit(folder, code):
    (Path(folder) / "tick-exit.txt").write_text(str(int(code)), encoding="utf-8")


def tick_invocations(folder):
    path = Path(folder) / "tick-invocations.jsonl"
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def run_cli(*argv, env=None, input_text=None, timeout=60):
    child_env = dict(os.environ)
    if env:
        child_env.update(env)
    return subprocess.run([sys.executable, str(CLI), *argv], input=input_text, text=True,
                          capture_output=True, timeout=timeout, env=child_env)


def parse_ask_output(stdout):
    match = re.search(r"yes --approval-id (\S+) --expect ([0-9a-f]{64})", stdout)
    if not match:
        raise AssertionError("the paste line was not in the ask output: " + stdout)
    return match.group(1), match.group(2)


class World:
    """Scratch home, data folder and fake tick script under one temporary folder."""

    def __init__(self, tmp):
        self.tmp = Path(tmp)
        self.home = self.tmp / "home"
        self.data = self.tmp / "data"
        self.ticks = self.tmp / "ticks"
        for folder in (self.home, self.data, self.ticks):
            folder.mkdir(parents=True, exist_ok=True)
        self.script = write_fake_tick(self.ticks)

    def approve(self, client_id=CLIENT, *, times=None, expires_at=EXPIRES, now=T0):
        return approve(client_id, data_dir=self.data, times=times, expires_at=expires_at, now=now)

    def register(self, client_id=CLIENT, *, times=None, platform_name="darwin", expires_at=EXPIRES,
                 now=T0, tick_script="default", home=None, data_dir=None, python=None):
        asked, approved, own = self.approve(client_id, times=times, expires_at=expires_at, now=now)
        script = self.script if tick_script == "default" else tick_script
        result = core.register(client_id, approved["approval_id"],
                               home=self.home if home is None else home,
                               data_dir=self.data if data_dir is None else data_dir,
                               platform_name=platform_name, tick_script=script,
                               python=sys.executable if python is None else python,
                               now=at(now), owner_id=OWNER_ID)
        return asked, approved, own, result

    def run_once(self, now, *, client_id=CLIENT, platform_name="darwin", **over):
        kwargs = dict(data_dir=self.data, platform_name=platform_name, now=at(now))
        kwargs.update(over)
        return runner.run_once(client_id, **kwargs)


def make_world():
    tmp = tempfile.TemporaryDirectory()
    return tmp, World(tmp.name)
