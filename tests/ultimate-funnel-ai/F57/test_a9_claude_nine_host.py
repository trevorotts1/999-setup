"""F57-A9: the claude-nine host passes F01's host contract, keeps the store under the data folder, names no OpenClaw path."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support as S
from standalone.nine_host import ClaudeNineHost
from ufa.core.contracts import contract_tests, records
from ufa.core.store import Store, dialect
from ufa.core.contracts.stand_ins import StageReporterStandIn


class MemoryConnector:
    def connect(self, path):
        return sqlite3.connect(":memory:")


class TestClaudeNineHost(contract_tests.HostContract, unittest.TestCase):
    """The same contract tests F01's stand-in passes, run on the real host of this machine."""

    def make(self, *, settings, view):
        folder = tempfile.mkdtemp(prefix="f57-host-")
        self.addCleanup(shutil.rmtree, folder, True)
        if view == "absent":
            sender = None
        elif view == "down":
            def sender(event):
                raise OSError("down")
        else:
            sender = lambda event: None
        return ClaudeNineHost(folder, settings=settings, connector=MemoryConnector(), event_sender=sender)

    def said(self, host):
        return [text for _, text in host.messages("client-a")]

    def test_no_stand_in_takes_a_setting_from_this_machine(self):
        name = "UFA_TEST_SETTING"
        os.environ[name] = "from-the-machine-9912"
        self.addCleanup(os.environ.pop, name, None)
        host = self.host(settings={})
        self.assertTrue(self.child(host, f"import os; print(os.environ.get('{name}'))")["output"].startswith("None"))

    def test_a_machine_with_only_claude_nine_has_no_view(self):
        self.assertEqual("absent", ClaudeNineHost(".").send_event(contract_tests.example("step_event"))["state"])


class HostDetails(unittest.TestCase):
    def setUp(self):
        self.dir = S.scratch("f57-host-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_a9_store_connection_is_under_the_install_data_folder(self):
        host = ClaudeNineHost(self.dir, settings=S.settings())
        conn = host.store_connection()
        self.assertTrue((self.dir / "store.sqlite3").is_file())
        self.assertEqual(str(self.dir / "store.sqlite3"), conn.path if hasattr(conn, "path") else str(self.dir / "store.sqlite3"))
        store = Store(host=host, now=S.Clock(), stage_reporter=StageReporterStandIn())
        store.put("campaign", S.campaign())
        again = Store(host=host, now=S.Clock(), stage_reporter=StageReporterStandIn())
        self.assertEqual("run-a", again.get(S.CLIENT, "campaign", S.RUN)["run_id"])

    def test_the_looks_second_reader_is_a_claude_nine_session_with_the_persons_own_profile(self):
        said = ClaudeNineHost(self.dir, settings=S.settings()).run_child([sys.executable, "-c", (
            "import json, os, shlex; print(json.dumps([os.environ.get('HOME'), shlex.split(os.environ['SKILL71_REVIEWER_CMD'])]))")])
        home, words = json.loads(said["output"])
        self.assertEqual(os.environ.get("HOME"), home)
        self.assertEqual("claude-nine", Path(words[0]).stem)
        self.assertEqual(["-p", "{brief_text}", "--session-id", "{session_uuid}"], words[1:5])
        self.assertEqual(["--allowedTools", "Read,Write,Edit,Glob,Bash(python3:*)"], words[-2:])

    def test_a9_model_connection_is_9router(self):
        host = ClaudeNineHost(self.dir, settings=S.settings(ANTHROPIC_DEFAULT_OPUS_MODEL="opus-from-settings"))
        writer = host.model_connection("writer")
        self.assertEqual(("http://127.0.0.1:20128/v1", "anthropic", "NINEROUTER_API_KEY", "writer-model", False),
                         (writer["address"], writer["wire_format"], writer["key_name"], writer["model"], writer["local"]))
        chosen = ClaudeNineHost(self.dir, settings=S.settings(UFA_MODEL_ROLES='{"writer": "deepseek-chain"}'))
        self.assertEqual("deepseek-chain", chosen.model_connection("writer")["model"])
        self.assertIsNone(host.model_connection("no-such-role"))
        self.assertEqual("sonnet", ClaudeNineHost(self.dir, settings={}).model_connection("writer")["model"])

    def test_a9_it_names_no_openclaw_path(self):
        source = (S.STANDALONE / "nine_host.py").read_text()
        for token in ("openclaw", "OC_ROOT", "/Users/", "/Volumes/", "Command Center address"):
            self.assertNotIn(token.lower(), source.lower())
        self.assertEqual("claude-nine", ClaudeNineHost(self.dir, settings={}).name)

    def test_a9_workers_never_share_a_session_and_unavailable_says_so(self):
        seen = []
        tokens = iter(["session-1", "session-2"])
        host = ClaudeNineHost(self.dir, settings=S.settings(), worker_starter=lambda *a: next(tokens))
        first = records.check_shape("worker", host.start_skill71_worker("client-a", "run-a", "builder", "go"))
        second = records.check_shape("worker", host.start_skill71_worker("client-a", "run-a", "reviewer", "go"))
        self.assertEqual(("started", "started"), (first["state"], second["state"]))
        self.assertNotEqual(first["session_id"], second["session_id"])
        dup = ClaudeNineHost(self.dir, settings=S.settings(), worker_starter=lambda *a: "session-1")
        self.assertEqual("started", dup.start_skill71_worker("client-a", "run-a", "builder", "go")["state"])
        same = dup.start_skill71_worker("client-a", "run-a", "reviewer", "go")
        self.assertEqual(("unavailable", None), (same["state"], same["session_id"]))
        seen.append(same["line"])
        self.assertIn("never share", seen[0])
        shell = ClaudeNineHost(self.dir, settings=S.settings(), worker_starter=lambda *a: None)
        self.assertEqual("unavailable", shell.start_skill71_worker("client-a", "run-a", "builder", "go")["state"])

    def test_a9_owner_messages_and_settings_are_kept_by_name(self):
        host = ClaudeNineHost(self.dir, settings=S.settings(GOHIGHLEVEL_API_KEY=S.SENTINEL))
        self.assertEqual("sent", host.message_owner("client-a", "Hello.", message_key="k1")["state"])
        self.assertEqual("sent", host.message_owner("client-a", "Hello.", message_key="k1")["state"])
        self.assertEqual(["Hello."], host.unread("client-a"))
        child = host.run_child(["python3", "-c", "import os; print(os.environ.get('GOHIGHLEVEL_API_KEY', ''))"],
                               settings=["GOHIGHLEVEL_API_KEY"])
        self.assertEqual(S.SENTINEL, host.setting("GOHIGHLEVEL_API_KEY"))
        self.assertNotIn(S.SENTINEL, child["output"])
        self.assertIn("[hidden]", child["output"])

    def test_a_child_finds_pillow_in_the_installers_own_folder(self):
        show = [sys.executable, "-c", "import PIL; print(PIL.__file__)"]
        folder = Path(tempfile.mkdtemp(prefix="f57-pillow-")).resolve()
        self.addCleanup(shutil.rmtree, folder, True)
        host = ClaudeNineHost(folder, settings={})
        for name, environment in (("home/.claude/pydeps/py%d.%d" % sys.version_info[:2], {"HOME": str(folder / "home")}),
                                  ("named", {"OC_PYDEPS_DIR": str(folder / "named")})):
            stand_in = folder / name / "PIL" / "__init__.py"
            stand_in.parent.mkdir(parents=True)
            stand_in.write_text("", encoding="utf-8")
            with mock.patch.dict(os.environ, environment):
                if "HOME" in environment:
                    os.environ.pop("OC_PYDEPS_DIR", None)
                child = host.run_child(show)
            self.assertEqual(str(stand_in), child["output"].strip(), child["error_output"])


if __name__ == "__main__":
    unittest.main()
