"""The 999 front door (U28a): AT29, AT36, AT37, AT39 and AT49, run as a person's session runs them.

Each test runs the real `bin/presentation-999` as a program. It starts the real builder in the
background, and the builder makes real web calls, all to one fake writing service on this
computer. Only three things are pretend: that service, the lane (tiny units instead of a deck)
and the computer's size. No key, no network, no real home folder.

Run from the top of the repository:
    python3 -m pytest .claude/skills/signature-presentation/tests
"""
from __future__ import annotations

import importlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1]
REPO = SKILL.parents[2]
SCRIPTS = SKILL / "scripts"
sys.path[:0] = [str(SCRIPTS), str(SKILL / "host")]

from runner import decisions as decisions_module  # noqa: E402
from runner.doors import claude  # noqa: E402
from runner.ledger import read_lines  # noqa: E402
from runner.run_folder import RunFolder  # noqa: E402

host = importlib.import_module("999_paths")

PAGE = "https://deck.example.test"
DS_ID, OR_ID, STRONG_ID = "ds/deepseek-flash", "deepseek/deepseek-v4.1-flash-1214", "opus-chain"
OPENROUTER_LIST = [OR_ID, "anthropic/claude-sonnet-4", "google/gemini-2.5-flash", "openai/gpt-4o-mini"]
ROUTER_OR_ID = "openrouter/" + OR_ID  # how the real router lists it, read live on 24 December 2026
LIVE = {"router": ["deepseek-chain", *("openrouter/" + i for i in OPENROUTER_LIST), STRONG_ID, DS_ID],
        "deepseek": ["deepseek-flash", "deepseek-v4-pro"], "openrouter": OPENROUTER_LIST}
KEYS = "DEEPSEEK_API_KEY=fake-deepseek\nOPENROUTER_API_KEY=fake-openrouter\n"

LANE = '''
import json
import runner.safe_width
from runner.unit_api import Failed, Unit

class RoomyComputer:
    """A pretend computer whose safe width is 1000."""
    def __init__(self, say=None): pass
    def room(self, in_flight): return max(0, 1000 - in_flight)
    def heavy_fits(self, kind, in_flight): return True

runner.safe_width.SafeWidth = RoomyComputer

def write(given):
    return given.save(given.writer.write("You write one slide.", given.unit.name).text)

def ask(given):
    if given.answer is None:
        return Failed("I need you to connect your page account.", ask="connect_pages")
    return given.save("installed after the answer")

def units(run_dir, asked):
    want = json.loads((run_dir / "plan" / "test-lane.json").read_text())
    folder = {"prompt": "prompts/{}.txt", "copy": "copy/{}.json"}
    out = [Unit(name, "deck", "bulk", folder[name.split("/")[0]].format(name.split("/")[1]), write)
           for name in want["write"]]
    if want.get("ask"):
        out.append(Unit("install/sales", "sales_page", "page_install", "pages/sales-install.json", ask))
    return out + [Unit("plan/note", "plan", "local", "plan/note.txt", lambda given: given.save("ok"))]
'''


class Service:
    """One fake writing service: /router, /deepseek and /openrouter, each with /models and /chat/completions."""

    def __init__(self):
        self.calls, self.lock, self.gate = [], threading.Lock(), threading.Event()
        self.hold_until, self.broken, self.active, self.most_active, self.all_at = 0, (), 0, 0, None
        service = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, kind, body):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                ids = LIVE[self.path.split("/")[1]] if self.path.endswith("/models") else []
                self.reply(200, "application/json", json.dumps({"data": [{"id": i} for i in ids]}).encode())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                name = self.path.split("/")[1]
                with service.lock:
                    service.calls.append({"to": name, "path": self.path, "body": body,
                                          "key": self.headers.get("Authorization")})
                    service.active += 1
                    service.most_active = max(service.most_active, service.active)
                    if len(service.calls) >= service.hold_until:
                        service.all_at = service.all_at or time.monotonic()
                        service.gate.set()
                service.gate.wait(12)
                with service.lock:
                    service.active -= 1
                if name in service.broken:
                    return self.reply(500, "text/plain", b"down")
                piece = {"choices": [{"delta": {"content": "written by " + name}, "finish_reason": "stop"}]}
                self.reply(200, "text/event-stream",
                           f"data: {json.dumps(piece)}\n\ndata: [DONE]\n\n".encode())

        class Server(ThreadingHTTPServer):
            daemon_threads, request_queue_size = True, 256

        self.server = Server(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class Box:
    """A pretend computer with this skill installed, a home folder, a project and one run folder."""

    def __init__(self, root, service):
        self.root, self.service = root, service
        self.skill = root / "skills" / "signature-presentation"
        self.project, self.home, self.run = root / "my project", root / "home", root / "openclaw" / "run 1"
        for part in ("bin", "host", "scripts/runner", "scripts/presentation_job"):
            shutil.copytree(SKILL / part, self.skill / part,
                            ignore=shutil.ignore_patterns("__pycache__", "tests", "lanes"))
        (self.skill / "scripts/runner/lanes").mkdir()
        (self.skill / "scripts/runner/lanes/test_lane.py").write_text(LANE, encoding="utf-8")
        for folder in (self.project, self.home / ".claude-nine", root / "bin"):
            folder.mkdir(parents=True)
        self.notices, self.helpers = root / "notices.txt", root / "helpers.txt"
        for name, log in (("osascript", self.notices), ("notify-send", self.notices),
                          ("claude", self.helpers), ("claude-nine", self.helpers), ("openclaw", self.helpers)):
            tool = root / "bin" / name
            tool.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> "{log}"\n', encoding="utf-8")
            tool.chmod(0o755)
        self.env = {"PATH": f"{root / 'bin'}:{os.environ['PATH']}", "HOME": str(self.home),
                    "PYTHONDONTWRITEBYTECODE": "1", "PRESENTATION_DECISION_BASE_URL": PAGE}

    def claude_nine(self):
        folder = self.home / ".claude-nine"
        (folder / "settings.json").write_text(
            json.dumps({"env": {"ANTHROPIC_BASE_URL": f"{self.service.base}/router/v1"}}), encoding="utf-8")
        self.env["CLAUDE_CONFIG_DIR"] = str(folder)
        return self

    def claude_code(self, api_docs):
        self.env.update(DEEPSEEK_BASE_URL=f"{self.service.base}/deepseek/v1",
                        OPENROUTER_BASE_URL=f"{self.service.base}/openrouter/v1")
        (self.project / "API docs.md").write_text(api_docs, encoding="utf-8")
        return self

    def new_run(self, write=(), ask=False):
        RunFolder.create(self.run, run="run-1", title="Test", asked=["deck", "sales_page", "plan"])
        (self.run / "plan/test-lane.json").write_text(json.dumps({"write": list(write), "ask": ask}),
                                                      encoding="utf-8")
        return self

    def front(self, *args, **env):
        return subprocess.run([sys.executable, str(self.skill / "bin/presentation-999"), *args],
                              cwd=self.project, env={**self.env, **env}, capture_output=True, text=True, timeout=60)

    def start(self):
        done = self.front("--start", "--run-dir", str(self.run))
        assert done.returncode == 0, done.stderr + self.log()
        return json.loads(done.stdout)

    def status(self):
        done = self.front("--status", "--run-dir", str(self.run))
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    def log(self):
        path = self.run / "runner.log"
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def state(self):
        return json.loads((self.run / "RUN.json").read_text(encoding="utf-8"))["state"]

    def unit(self, name):
        units = json.loads((self.run / "units.json").read_text(encoding="utf-8"))["units"]
        return units.get(name, {}).get("state")

    def events(self, event, unit=None):
        return [line for line in read_lines(self.run / "ledger.jsonl")
                if line["event"] == event and unit in (None, line.get("unit"))]

    def wait(self, check, seconds=30):
        end = time.monotonic() + seconds
        while not check():
            assert time.monotonic() < end, "waited too long\n" + self.log()
            time.sleep(0.05)

    def kill(self):
        """Hard-kill the background builder, the way a crash or a closed computer does.

        The watchdog twin is stopped first, so it cannot start the builder again during
        teardown or in a test that expects a killed builder to stay stopped (U9b).
        """
        for name in ("watchdog.pid", ".engine.pid"):
            try:
                os.kill(int((self.run / name).read_text()), signal.SIGKILL)
            except (OSError, ValueError):
                pass


@pytest.fixture
def box(tmp_path):
    service = Service()
    made = Box(tmp_path, service)
    yield made
    made.kill()
    service.gate.set()
    service.server.shutdown()
    service.server.server_close()


def slides(step, count):
    return [f"{step}/slide-{n:03d}" for n in range(1, count + 1)]


# --- AT37 ---------------------------------------------------------------------------------------

def test_at37_100_prompt_calls_reach_the_router_in_10_seconds_and_no_helper_agent_starts(box):
    box.claude_nine().new_run(write=slides("prompt", 100))
    (box.project / "API docs.md").write_text(KEYS, encoding="utf-8")
    box.service.hold_until = 100  # no call is answered until all 100 are there: a narrow run fails
    begin = time.monotonic()
    box.start()
    box.wait(lambda: box.state() == "done")
    assert box.service.all_at - begin <= 10.0
    assert box.service.most_active == 100 and len(box.service.calls) == 100
    for call in box.service.calls:
        assert call["path"] == "/router/v1/chat/completions" and call["body"]["model"] == DS_ID
        assert call["key"] is None, "claude-nine: the router holds the keys, none is looked for or sent"
    assert not box.helpers.exists(), "no helper agent was started"
    status = box.status()
    assert status["progress"] == "It is finished. Prompts 100/100." and status["questions"] == []


# --- AT36 ---------------------------------------------------------------------------------------

def test_at36_a_run_started_in_openclaw_and_killed_is_finished_from_claude_nine(box):
    box.claude_nine().new_run(write=slides("copy", 3))
    child = subprocess.Popen([sys.executable, str(SCRIPTS / "runner/tests/U28b/openclaw_child.py"),
                              "--run-dir", str(box.run)], env=box.env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        box.wait(lambda: box.unit("copy/slide-002") == "started" and box.unit("copy/slide-001") == "done"
                 and box.unit("copy/slide-003") == "done")
        busy = box.start()  # the OpenClaw runner is alive: nothing second is started
        assert busy["running"] is True and not (box.run / ".engine.pid").exists()
    finally:
        child.kill()
        child.wait(timeout=10)
    stopped = box.status()
    assert stopped["running"] is False and "Start it again" in stopped["progress"]

    box.start()
    box.wait(lambda: box.state() == "done")
    for name in slides("copy", 3):
        assert len(box.events("done", name)) == 1, f"{name} was made once only"
    assert [call["body"]["messages"][-1]["content"] for call in box.service.calls] == ["copy/slide-002"]
    assert len(box.events("runner_restarted")) == 1


# --- AT29 ---------------------------------------------------------------------------------------

def notice_token(box):
    box.wait(lambda: box.notices.exists() and "/d/" in box.notices.read_text(encoding="utf-8"))
    [notice] = box.notices.read_text(encoding="utf-8").splitlines()
    assert f"Your deck needs you. Tap to answer. {PAGE}/d/" in notice
    return re.search(r"/d/([\w-]+)", notice).group(1)


def test_at29_idle_session_the_notice_fires_the_page_answers_and_the_unit_goes_on(box):
    box.claude_nine().new_run(ask=True)
    box.start()  # the session's one command is over: from here nobody types anything
    token = notice_token(box)

    [question] = box.status()["questions"]
    assert (question["id"], question["unit"]) == ("connect_pages", "install/sales")
    assert "Type A or B." in question["print"] and str(box.root) not in question["print"]
    [asked] = question["AskUserQuestion"]["questions"]
    assert asked["question"] in question["print"] and len(asked["header"]) <= 12
    assert [option["description"] for option in asked["options"]] == ["Recommended", "Another choice"]
    for option in asked["options"]:
        assert option["label"] in question["print"], "the box and the printed words show the same choices"

    assert claude.answer_from_page(box.run, token, "B")["answered_from"] == "page"
    assert box.status()["questions"] == []
    late = box.front("--decide", "--run-dir", str(box.run), "--id", "connect_pages",
                     "--unit", "install/sales", "--choice", "A")
    assert (late.returncode, late.stdout) == (0, "Already answered: B.\n")
    box.wait(lambda: box.state() == "done")
    assert (box.run / "pages/sales-install.json").read_text() == "installed after the answer"
    assert len(box.notices.read_text(encoding="utf-8").splitlines()) == 1, "one notice for one question"


def test_at29_closed_session_the_page_still_answers_and_the_next_start_finishes(box):
    box.claude_nine().new_run(ask=True)
    box.start()
    token = notice_token(box)
    box.kill()
    box.wait(lambda: box.status()["running"] is False)
    assert claude.answer_from_page(box.run, token, "A")["state"] == "answered"
    box.start()
    box.wait(lambda: box.state() == "done")
    assert box.unit("install/sales") == "done"


def test_at29_the_terminal_answers_first_and_the_page_shows_it(box):
    box.claude_nine().new_run(ask=True)
    box.start()
    token = notice_token(box)
    wrong = box.front("--decide", "--run-dir", str(box.run), "--id", "nothing", "--unit", "x/y", "--choice", "A")
    assert wrong.returncode == 2 and "Traceback" not in wrong.stderr
    saved = box.front("--decide", "--run-dir", str(box.run), "--id", "connect_pages",
                      "--unit", "install/sales", "--choice", "B")
    assert (saved.returncode, saved.stdout) == (0, "Saved your answer: B.\n")
    with pytest.raises(decisions_module.AlreadyAnswered, match="Already answered: B."):
        claude.answer_from_page(box.run, token, "A")
    box.wait(lambda: box.state() == "done")


# --- AT49 ---------------------------------------------------------------------------------------

def test_at49_both_keys_every_first_try_goes_to_deepseek_direct(box):
    box.claude_code(KEYS).new_run(write=slides("copy", 3))
    box.start()
    box.wait(lambda: box.state() == "done")
    assert [(call["to"], call["key"]) for call in box.service.calls] == [("deepseek", "Bearer fake-deepseek")] * 3
    assert box.events("decision_opened") == []


def test_at49_only_an_openrouter_key_carries_the_provider_block_and_asks_nothing(box):
    box.claude_code("DEEPSEEK_API_KEY=replace_with_real_key\n").new_run(write=slides("copy", 2))
    box.env["OPENROUTER_API_KEY"] = "key-from-the-session"  # settings.json `env` puts it here
    box.start()
    box.wait(lambda: box.state() == "done")
    assert len(box.service.calls) == 2
    for call in box.service.calls:
        assert (call["to"], call["key"]) == ("openrouter", "Bearer key-from-the-session")
        assert call["body"]["model"] == OR_ID
        assert call["body"]["provider"] == {"sort": "throughput",
                                            "max_price": {"prompt": 0.30, "completion": 1.20}}
    assert box.events("decision_opened") == [] and box.status()["questions"] == []


def test_at49_a_deepseek_that_always_fails_ends_done_on_openrouter_at_rung_3(box):
    box.claude_code(KEYS).new_run(write=slides("copy", 2))
    box.service.broken = ("deepseek",)
    box.start()
    box.wait(lambda: box.state() == "done", seconds=60)
    for name in slides("copy", 2):
        assert [line["rung"] for line in box.events("done", name)] == [3]
        mine = [call["to"] for call in box.service.calls if name in json.dumps(call["body"])]
        assert mine[-1] == "openrouter" and set(mine[:-1]) == {"deepseek"}
    assert box.events("decision_opened") == []


def test_at49_no_writer_key_opens_slow_provider_and_the_run_is_not_dead(box):
    placeholders = KEYS.replace("fake-deepseek", "replace_with_real_key").replace(
        "fake-openrouter", "replace_with_real_key")
    box.claude_code(placeholders).new_run(write=slides("copy", 1))
    box.start()
    box.wait(lambda: box.unit("plan/note") == "done" and box.status()["questions"])
    status = box.status()
    assert status["running"] is True
    [slow] = [q for q in status["questions"] if q["id"] == "slow_provider" and q["unit"] == "run"]
    [asked] = slow["AskUserQuestion"]["questions"]
    assert asked["options"][0] == {"label": "A. Keep going", "description": "Recommended"}
    assert box.service.calls == []


def test_at49_models_confirms_the_ds_rule_and_the_strong_writer_on_the_live_list(box):
    done = box.claude_nine().front("--models")
    report = json.loads(done.stdout)
    assert (report["bulk_id"], report["next_id"], report["strong_id"]) == (DS_ID, ROUTER_OR_ID, STRONG_ID)
    assert report["ds_rule_holds"] is True and report["strong_rule_holds"] is True
    assert report["openrouter_is_second"] is True


def test_at49_openrouter_is_second_even_when_an_ollama_model_is_listed_first(box, monkeypatch):
    """The operator Mac's real list has this order, so its second writer is Ollama Cloud today (P7)."""
    monkeypatch.setitem(LIVE, "router", ["ollama/deepseek-v4.1-flash:1214", *LIVE["router"]])
    report = json.loads(box.claude_nine().front("--models").stdout)
    assert report["openrouter_is_second"] is True


# --- AT39 ---------------------------------------------------------------------------------------

def test_at39_the_start_hook_is_silent_with_an_empty_environment_and_logs_one_line(tmp_path):
    skill = tmp_path / "skill copy"
    for part in ("hooks", "scripts/hooks"):
        shutil.copytree(SKILL / part, skill / part, ignore=shutil.ignore_patterns("__pycache__"))
    registered = json.loads((skill / "hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert list(registered) == ["SessionStart"]
    [[command]] = [[hook["command"] for hook in group["hooks"]] for group in registered["SessionStart"]]
    for starts in (1, 2):
        done = subprocess.run(["/bin/bash", "-c", command.replace("${CLAUDE_PLUGIN_ROOT}", str(skill))],
                              input="", env={}, cwd=tmp_path, capture_output=True, text=True, timeout=60)
        assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
        lines = [line for log in skill.rglob("sp-session-start.jsonl")
                 for line in log.read_text(encoding="utf-8").splitlines()]
        assert len(lines) == starts


def test_at39_this_repository_ships_one_plugin_file_for_the_skill():
    # The other half, three installed copies down to one, is nine-router-setup/tests/test-skills-only.sh.
    named = [path for path in REPO.rglob(".claude-plugin/plugin.json")
             if json.loads(path.read_text(encoding="utf-8")).get("name") == "signature-presentation"]
    assert named == [SKILL / ".claude-plugin/plugin.json"]


# --- the switch, the refusals, the words ----------------------------------------------------------

def test_build_follows_the_switch_and_the_old_engine_is_found(box):
    """Unset or old: the packaged wrapper finds this tree's engine and its manifest. new: --start."""
    for name in ("build_deck.py", "run_signature_deck.py", "presentation-resolve-scripts.sh"):
        shutil.copy2(SCRIPTS / name, box.skill / "scripts" / name)
    (box.skill / "scripts/presentation-canonical-entry.sh").write_text(
        'echo "OLD ENGINE $PRESENTATION_MANIFEST"\n', encoding="utf-8")
    manifest = "universal-sops/presentation-slide-craft/PIPELINE-MANIFEST.json"
    assert (SKILL / manifest).is_file()
    for switch in ({}, {"PRESENTATION_ENGINE": "old"}):
        old = box.front("--build", "--slides", "slides.json", **switch)
        assert old.returncode == 0, old.stderr
        assert old.stdout.strip() == f"OLD ENGINE {box.skill.resolve() / manifest}"
    box.claude_nine().new_run()
    new = box.front("--build", "--run-dir", str(box.run), PRESENTATION_ENGINE="new")
    assert new.returncode == 0 and "OLD ENGINE" not in new.stdout, new.stderr
    box.wait(lambda: box.state() == "done")


def test_start_refuses_in_plain_words_and_starts_nothing(box):
    (box.root / "empty").mkdir()
    not_a_run = box.front("--start", "--run-dir", str(box.root / "empty"))
    assert not_a_run.returncode == 2 and "not a run yet" in not_a_run.stderr
    box.new_run()
    no_router = box.front("--start", "--run-dir", str(box.run), PRESENTATION_HOST="claude-nine")
    assert no_router.returncode == 1 and "local writing router" in no_router.stderr
    assert "Traceback" not in no_router.stderr and not (box.run / ".engine.pid").exists()


def test_status_shows_the_newest_error_without_its_code_or_detail(box):
    from runner.errors import show_error
    box.new_run()
    shown = show_error("E01", detail="raw service reply 402", run_dir=box.run, place="terminal")
    error = box.status()["newest_error"]
    assert error["message"] == shown.text and "What to do:" in error["message"]
    assert "402" not in json.dumps(error) and "E01" not in json.dumps(error)


@pytest.mark.parametrize("env, want", [
    ({}, "claude-code"),
    ({"CLAUDE_CONFIG_DIR": "/home/x/.claude-nine"}, "claude-nine"),
    ({"ANTHROPIC_BASE_URL": "http://127.0.0.1:9/v1"}, "claude-nine"),
    ({"ANTHROPIC_BASE_URL": "https://api.example.test"}, "claude-code"),
    ({"PRESENTATION_HOST": "claude-code", "CLAUDE_CONFIG_DIR": "/home/x/.claude-nine"}, "claude-code")])
def test_host_name(env, want):
    assert host.host_name(env) == want


def test_the_plan_sends_the_session_to_the_guide_and_the_guide_has_the_rules(tmp_path):
    plan = host.plan(tmp_path, host.default_run_dir(tmp_path))
    guide = " ".join(Path(plan["read_this_first"]).read_text(encoding="utf-8").split())
    for words in ("AskUserQuestion", "Type A, B or C.", "Already answered: B.", "never start helper agents",
                  "Your deck needs you. Tap to answer.", "Never answer for the person", "`newest_error`"):
        assert words in guide, words
    for mode in ("start", "status", "decide", "models"):
        assert f"--{mode}" in plan["commands"][mode] and f"--{mode}" in guide


def test_no_model_id_limit_or_price_is_typed_into_the_front_door():
    code = (SKILL / "bin/presentation-999").read_text(encoding="utf-8") + \
        (SKILL / "host/999_paths.py").read_text(encoding="utf-8")
    for typed in ("ds/", "deepseek-flash", "deepseek-v4", "deepseek-chain", STRONG_ID, "20128", "0.30", "1.20", "2500"):
        assert typed not in code, typed
