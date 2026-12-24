"""The claude-nine machine's implementation of the host interface frozen in F01.

This is the one place of the standalone pack that says where things are on the machine: the skills
installed beside this one, the store and the run files under the install's own data folder, the
settings a child process needs (by name), and 9Router as the model connection. There is no Command
Center here, so an event is stored and never sent, and a message to the owner is kept until the person
next asks. Every other engine file asks the host through the eight questions of `Host`.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
ENGINE = HERE / "engine" / "86-ultimate-funnel-ai"
for _entry in (str(ENGINE), str(SKILL)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from owner import local  # noqa: E402
from ufa.core.contracts import records, validate  # noqa: E402
from ufa.core.contracts.interfaces import NoClient, NotAvailable, Refusal  # noqa: E402

ROUTER = "http://127.0.0.1:20128/v1"
ROUTER_KEY = "NINEROUTER_API_KEY"  # the name only, as the shared key canon spells it
# The models the person chose for claude-nine at set-up. UFA_MODEL_ROLES ({"role": "model"}) overrides them.
ROLE_SETTINGS = {"writer": ("ANTHROPIC_DEFAULT_SONNET_MODEL", "sonnet"),
                 "reviewer": ("ANTHROPIC_DEFAULT_OPUS_MODEL", "opus")}  # the 9Router aliases when unset
# 999 installs these skills under their plain names. Any other skill is found by its number, "48-...".
FOLDERS = {6: "ghl-install-pages", 38: "conversational-ai-system", 44: "convert-and-flow-operator",
           49: "signature-funnel", 50: "email-engine", 71: "blackceo-signature-page",
           78: "signature-product-selection", 79: "signature-order-form", 80: "signature-upsell",
           81: "signature-downsell", 82: "signature-thank-you", 83: "black-friday-launcher"}
# Standing alone nothing may reach a Command Center, whatever this shell happens to carry.
NOT_HERE = ("MISSION_CONTROL_URL", "MC_API_TOKEN", "WEBHOOK_SECRET", "CC_WEBHOOK_SECRET")
# The two sentences a person hears once. The first is the engine's own, word for word.
NO_APP = "The app is not turned on for you yet. I can do it here."
NO_BOARD = "There is no board here. Say 'show my campaign' to see where things stand."
WORKER_SECONDS = 1800
WORKER_TOOLS = "Read,Write,Edit,Glob,Bash(python3:*)"
_SECRET_SETTING = re.compile(r"(?i)(token|secret|password|passwd|api_?key|private_key|authorization|cookie)")


class ClaudeNineHost:
    """`data_dir` is the install's own data folder. `settings` replaces this machine's settings (tests);
    `event_sender`, `worker_starter` and `connector` replace what this machine would use."""

    name = "claude-nine"

    def __init__(self, data_dir=None, *, settings=None, skills_root=None, connector=None,
                 event_sender=None, worker_starter=None):
        self.data_dir = local.data_dir(data_dir)
        given = _machine_settings() if settings is None else settings
        self._settings = {name: value for name, value in given.items() if name not in NOT_HERE}
        self._skills = Path(skills_root) if skills_root else SKILL.parent
        self._connector, self._event_sender = connector, event_sender
        self._worker_starter = worker_starter or self._claude_nine_worker
        self._sessions = set()
        self._secrets = sorted((value for name, value in self._settings.items()
                                if value and _SECRET_SETTING.search(name)), key=len, reverse=True)

    def __repr__(self):
        return "ClaudeNineHost()"

    # ---- settings, by name ------------------------------------------------------------------------
    def setting(self, name, default=None):
        return self._settings.get(name) or default

    def settings_for_resolver(self):
        """A copy for a resolver that is asked by name. Never put in a result."""
        return dict(self._settings)

    def redact(self, text, given=()):
        for value in [*sorted(given, key=len, reverse=True), *self._secrets]:
            text = text.replace(value, "[hidden]")
        text = re.sub(r"(?i)\bbearer\s+\S+", "Bearer [hidden]", text)
        return records.SECRET_VALUE.sub("[hidden]", text)

    # ---- the eight questions ------------------------------------------------------------------------
    def model_connection(self, role):
        """9Router for every role. None: no model is set for it, and none is made up."""
        try:
            chosen = json.loads(self.setting("UFA_MODEL_ROLES", "{}"))
        except ValueError:
            chosen = {}
        model = chosen.get(role) if isinstance(chosen, dict) else None
        name, alias = ROLE_SETTINGS.get(role, (None, None))
        model = model or (self.setting(name) if name else None) or alias
        if not isinstance(model, str) or not model.strip():
            return None
        return records.check_shape("model_connection", {
            "role": role, "address": ROUTER, "wire_format": "anthropic", "key_name": ROUTER_KEY,
            "model": model.strip(), "local": False})

    def skill_folder(self, skill):
        """The folder of a skill installed with this pack, or None. A link that leaves the pack (to another
        install's copy) is not this pack's skill."""
        try:
            number = int(skill)
        except (TypeError, ValueError):
            return None
        # In a checkout the picture helpers sit in the installer's own folder; installed, they are beside us.
        checkout = SKILL.parents[2] / "installer-registration" / "helpers"
        for root in (self._skills, HERE / "helpers", checkout):
            try:
                names = sorted(os.listdir(root))
            except OSError:
                continue
            inside = SKILL.parents[2].resolve() if root == checkout else root.resolve()
            for entry in names:
                if entry == FOLDERS.get(number) or re.match(rf"0*{number}-", entry):
                    path = root / entry
                    if path.is_dir() and inside in path.resolve().parents:
                        return str(path)
        return None

    def shared_design(self):
        """The page design files every page skill shares, installed beside this pack, or None. The bundled engine
        looks for them beside itself, as in its own repository, so `compose` tells it where they are here."""
        checkout = SKILL.parents[2] / "installer-registration" / "helpers"
        for root in (self._skills, checkout):
            folder = (root / "shared-utils" / "signature_launch" / "design").resolve()
            if folder.is_dir() and root.resolve() in folder.parents:
                return folder
        return None

    def run_child(self, argv, *, settings=(), optional_settings=(), environment=None, folder=None,
                  input_text=None, timeout_seconds=600):
        argv = list(argv)
        if not argv:
            raise Refusal("no program was named")
        missing = [name for name in settings if not self._settings.get(name)]
        if missing:
            raise NotAvailable("these settings are missing on this machine: " + ", ".join(missing))
        given = {name: self._settings[name] for name in (*settings, *optional_settings) if self._settings.get(name)}
        env = {name: os.environ[name] for name in ("HOME", "PATH", "USER", "SYSTEMROOT", "USERPROFILE", "LOCALAPPDATA", "APPDATA")
               if name in os.environ}
        # Skill 71's look starts its own second reader, and must be told which program that is here. The words come first,
        # because --allowedTools takes every word after it.
        route = self.model_connection("reviewer")
        env["SKILL71_REVIEWER_CMD"] = " ".join(
            [shlex.quote(shutil.which("claude-nine") or "claude-nine"), "-p {brief_text} --session-id {session_uuid} --permission-mode acceptEdits",
             *(["--model", shlex.quote(route["model"])] if route else []), "--allowedTools", shlex.quote(WORKER_TOOLS)])
        # The shared prompt check looks for Skill 74 in other installs' folders unless it is told where it is.
        pictures = self.skill_folder(74)
        env["KIE_LIVE_ADAPTER_PATH"] = os.path.join(pictures, "scripts", "kie_live_adapter.py") if pictures else ""
        # The shared Version B builder reads the engine's contracts, and looks for them only beside itself.
        # The installer puts Pillow in its own folder (setup-macos.sh, setup-windows.ps1); the page checks import it.
        packages = os.environ.get("OC_PYDEPS_DIR") or os.path.expanduser(
            "~/.claude/pydeps/py%d.%d" % sys.version_info[:2])
        env["PYTHONPATH"] = os.pathsep.join([str(ENGINE), *([packages] if os.path.isdir(packages) else [])])
        env.update(environment or {})
        env.update(given)
        try:
            done = subprocess.run(argv, env=env, cwd=folder, input=input_text, capture_output=True, text=True,
                                  timeout=timeout_seconds)
            out, err, code, timed_out = done.stdout, done.stderr, done.returncode, False
        except subprocess.TimeoutExpired as exc:
            out, err, code, timed_out = exc.stdout, exc.stderr, -1, True
        except OSError as exc:
            raise NotAvailable(f"could not start {argv[0]}: {exc}") from None
        out, err = (text if isinstance(text, str) else "" for text in (out, err))
        return records.check_shape("child_result", {
            "exit_code": code, "output": self.redact(out, given.values()),
            "error_output": self.redact(err, given.values()), "timed_out": timed_out})

    def store_connection(self):
        """F04's one connector, on a file under the install's own data folder."""
        connector = self._connector
        if connector is None:
            from ufa.core.store import dialect as connector
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return connector.connect(str(self.data_dir / "store.sqlite3"))

    @property
    def workspace(self):
        return self.data_dir / "workspace"

    def run_folder(self, client_id, run_id):
        path = self.workspace / _run_path(client_id, run_id)
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    def keep_file(self, client_id, run_id, path, content):
        kept = _inside(client_id, run_id, path)
        if validate.problems(kept, {"$ref": "#/$defs/workspace_path"}, "common.json"):
            raise Refusal(f"{path!r} is not a workspace path")
        target = self.workspace / kept
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return kept

    def fetch_file(self, client_id, run_id, path):
        try:
            return (self.workspace / _inside(client_id, run_id, path)).read_bytes()
        except OSError:
            raise NotAvailable(f"{path!r} is not a file of this run") from None

    def start_skill71_worker(self, client_id, run_id, role, instructions):
        """A fresh claude-nine session for one Skill 71 worker. It has finished when this answers."""
        if role not in ("builder", "reviewer"):
            raise Refusal(f"a Skill 71 worker is a builder or a reviewer, not {role!r}")
        _run_path(client_id, run_id)
        try:
            session = self._worker_starter(client_id, run_id, role, instructions)
        except (OSError, subprocess.SubprocessError, NotAvailable) as exc:
            session, why = None, str(exc) if isinstance(exc, NotAvailable) else type(exc).__name__
        else:
            why = "it gave no new session, and two workers never share one"
        if not session or session in self._sessions:
            return records.check_shape("worker", {"session_id": None, "state": "unavailable",
                                                  "line": f"No page {role} session could be started: {why}."[:300]})
        self._sessions.add(session)
        return records.check_shape("worker", {"session_id": session, "state": "started",
                                              "line": f"The page {role} has worked in its own session."})

    def _claude_nine_worker(self, client_id, run_id, role, instructions):
        program = shutil.which("claude-nine")
        if not program:
            raise NotAvailable("the claude-nine command is not on this machine")
        session, route = str(uuid.uuid4()), self.model_connection(role)
        argv = [program, "-p", "--session-id", session, "--permission-mode", "acceptEdits",
                "--allowedTools", WORKER_TOOLS, *(["--model", route["model"]] if route else [])]
        # Not this session's environment: claude-nine starts from the person's own profile and key helper.
        env = {name: os.environ[name] for name in ("HOME", "PATH", "USER", "LANG", "USERPROFILE", "LOCALAPPDATA",
                                                   "APPDATA", "SYSTEMROOT", "TMPDIR", "TEMP") if name in os.environ}
        done = subprocess.run(argv, input=instructions, env=env, cwd=self.run_folder(client_id, run_id),
                              capture_output=True, text=True, timeout=WORKER_SECONDS)
        if done.returncode:
            raise NotAvailable(f"claude-nine stopped with exit code {done.returncode}")
        return session

    # ---- the owner, who is at this terminal or not here ---------------------------------------------
    def _inbox(self, client_id, name):
        return self.data_dir / "messages" / f"{_named(client_id).replace(':', '+')}.{name}"

    def messages(self, client_id):
        """[(message_key, text)] for this client, oldest first."""
        try:
            lines = self._inbox(client_id, "jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return [(row["message_key"], row["text"]) for row in map(json.loads, lines)]

    def message_owner(self, client_id, text, *, message_key):
        """Kept once per key; `unread` gives it to the person the next time anything is asked here."""
        if message_key == "ufa-scheduler:no-view":  # the engine's word for no Command Center
            self.say_once(client_id, NO_BOARD)
            text = None
        if text and message_key not in [key for key, _ in self.messages(client_id)]:
            _append(self._inbox(client_id, "jsonl"), json.dumps({"message_key": message_key, "text": text}))
        return records.check_shape("owner_message", {
            "message_key": message_key, "state": "sent",
            "line": "Kept on this machine and said the next time you ask here."})

    def say_once(self, client_id, sentence):
        self.message_owner(client_id, sentence, message_key="once:" + ("no-app" if sentence == NO_APP else "no-board"))

    def unread(self, client_id):
        shown = self._inbox(client_id, "shown")
        seen = shown.read_text(encoding="utf-8").splitlines() if shown.is_file() else []
        fresh = [(key, text) for key, text in self.messages(client_id) if key not in seen]
        for key, _ in fresh:
            _append(shown, key)
        return [text for _, text in fresh]

    def send_event(self, event):
        records.check(records.event_kind(event), event)
        if self._event_sender is None:
            return _answer("absent", "There is no board on this machine; the event is kept in the campaign.")
        try:
            self._event_sender(event)
        except Exception:  # noqa: BLE001 - a view that is down loses nothing
            return _answer("unreachable", "The view could not be reached.")
        return _answer("sent", "Stored.")


def _answer(state, line):
    return records.check_shape("event_answer", {"state": state, "line": line})


def _named(client_id):
    if not isinstance(client_id, str) or not client_id.strip():
        raise NoClient("no client is named")
    if validate.problems(client_id, {"$ref": "#/$defs/id"}, "common.json"):
        raise Refusal(f"{client_id!r} is not an id")
    return client_id


def _run_path(client_id, run_id):
    _named(client_id)
    if validate.problems(run_id, {"$ref": "#/$defs/id"}, "common.json"):
        raise Refusal(f"{run_id!r} is not an id")
    return "runs/" + "/".join(value.replace(":", "+") for value in (client_id, run_id))  # a path carries no colon


def _inside(client_id, run_id, path):
    base = _run_path(client_id, run_id)
    inner = path[len(base) + 1:] if isinstance(path, str) and path.startswith(base + "/") else path
    if (not isinstance(inner, str) or not Path(inner).parts or Path(inner).is_absolute()
            or ".." in Path(inner).parts or inner.startswith(("~", "runs/"))):
        raise NotAvailable(f"{path!r} is not a file of this run")
    return f"{base}/{Path(inner).as_posix()}"


def _append(path, line):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _machine_settings():
    """This process's settings, then the one secrets file of this install (the file $SECRETS_ENV names,
    the same store ADAPTER.md's session-seed check uses) for a name the process does not hold."""
    values = dict(os.environ)
    path = values.get("SECRETS_ENV", "").strip()
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines() if path else []
    except OSError:
        lines = []
    for line in lines:
        found = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if found and not values.get(found[1]):
            values[found[1]] = found[2].strip().strip("'\"")
    return values
