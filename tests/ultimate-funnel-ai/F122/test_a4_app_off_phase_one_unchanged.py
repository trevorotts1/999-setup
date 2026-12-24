"""F122-A4 — with the app off, phase one's 999 skill behaves exactly as before."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from support import (
    APP_OFF_SENTENCE,
    F56_DIR,
    ROOT,
    SKILL_PARENT,
    STUDIO_DIR,
    StandInForwarder,
    StudioSession,
    session_for,
)
from standin_forwarder import DEFAULT_URL


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class TestWhenThereIsNoApp(unittest.TestCase):
    def test_without_command_center_every_mapped_sentence_says_the_exact_phase_one_line_and_calls_nothing(self):
        calls = []

        def must_not_call(request):
            calls.append(request)
            raise AssertionError("no forwarder call may be made while the app is off")

        for env in ({}, {"UFA_COMMAND_CENTER_URL": DEFAULT_URL}):
            session = StudioSession(environ=env, transport=must_not_call)
            self.assertFalse(session.configured())
            for sentence in ("open my funnel app", "let me drive", "have the app build that page", "what did the app finish?"):
                result = session.route(sentence, request_key="req-off-1")
                self.assertEqual(result["state"], "app_off")
                self.assertEqual(result["sentence"], APP_OFF_SENTENCE)
                self.assertEqual(result["sentence"], "The app is not turned on for you yet. I can do it here.")
                self.assertIsNone(result["call"])
                self.assertEqual(result["next_step"], "chat")
                self.assertFalse(result["local_fallback"])
        self.assertEqual(calls, [])

    def test_an_unpaired_or_app_off_box_answers_with_the_exact_sentence_and_starts_nothing(self):
        for kwargs in ({"paired": False}, {"app_on": False}):
            forwarder = StandInForwarder(**kwargs)
            session = session_for(forwarder)
            result = session.route("have the app build that page", request_key="req-off-2", words="Build it.")
            self.assertEqual(result["state"], "app_off")
            self.assertEqual(result["sentence"], APP_OFF_SENTENCE)
            self.assertIsNone(result["call"])
            self.assertFalse(result["local_fallback"])
            self.assertEqual(len(forwarder.requests), 1)
            self.assertEqual(forwarder.called("start_chat"), [])

    def test_cli_with_no_command_center_prints_the_sentence_and_exits_cleanly(self):
        tmp_parent = os.environ.get("TMPDIR") or None
        with tempfile.TemporaryDirectory(dir=tmp_parent) as folder:
            env = {"HOME": folder, "TMPDIR": folder, "LANG": "C", "PATH": "/usr/bin:/bin"}
            completed = subprocess.run(
                [sys.executable, "-I", str(STUDIO_DIR / "door.py"), "route",
                 "--sentence", "open my funnel app", "--request-key", "req-cli-off"],
                cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60, check=False,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["state"], "app_off")
        self.assertEqual(payload["sentence"], APP_OFF_SENTENCE)
        self.assertIsNone(payload["call"])


class TestPhaseOneSkillUnchanged(unittest.TestCase):
    def test_phase_one_owner_schedule_and_paired_modules_still_behave_as_before(self):
        from owner import local, shapes
        from paired import paired_adapter

        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as folder:
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertIsNone(local.paired(folder))
            self.assertEqual(shapes.canonical({"b": 1, "a": 2}), '{"a":2,"b":1}')

            engine = _load_module("f122_f56_standin", F56_DIR / "standin_engine.py").StandInEngine()
            clock = lambda: datetime(2026, 12, 23, 5, 30, 0, tzinfo=timezone.utc)  # noqa: E731
            adapter = paired_adapter.PairedAdapter.pair(
                engine.address,
                client_id="client-a",
                transport=engine.transport,
                environ={"UFA_PAIRED_ENGINE_TOKEN": engine.token},
                now=clock,
            )
            engine.seed_run("run-a", revision=1, state="running")
            self.assertEqual(adapter.status("run-a")["state"], "running")
            first = adapter.submit_action(
                "run-a", "campaign.set_mode", {"working_mode": "do_it_for_me"},
                request_key="req-phase-one", expected_revision=1,
            )
            self.assertEqual(first["state"], "done")
            again = adapter.submit_action(
                "run-a", "campaign.set_mode", {"working_mode": "do_it_for_me"},
                request_key="req-phase-one", expected_revision=1,
            )
            self.assertEqual(again["command_id"], first["command_id"])
            self.assertEqual(engine.command_executions, ["req-phase-one"])
            self.assertEqual(sorted(paired_adapter.SCHEMA["operations"]), sorted([
                "pair", "capabilities", "status", "reopen", "events", "reports", "submit", "send_event",
            ]))
            self.assertNotIn("studio", paired_adapter.__file__)

        skill_text = (SKILL_PARENT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_text.startswith("---\n"))
        self.assertIn("name: ultimate-funnel-ai", skill_text)
        self.assertIn("paired mode", skill_text)
        registration = json.loads((SKILL_PARENT / "paired" / "registration.json").read_text(encoding="utf-8"))
        self.assertEqual(registration["features"], ["F56"])
        self.assertFalse(registration["installation"]["local_campaign_writer"])
        self.assertFalse(registration["installation"]["standalone_writer"])
        self.assertEqual(registration["installation"]["openclaw_paths"], [])
        self.assertFalse((SKILL_PARENT / "studio" / "door.py").samefile(SKILL_PARENT / "paired" / "paired_adapter.py"))

    def test_studio_never_imports_or_edits_a_phase_one_module(self):
        source = (STUDIO_DIR / "door.py").read_text(encoding="utf-8")
        for name in ("from owner", "import owner", "from schedule", "import schedule",
                     "from paired", "import paired", "paired_adapter", "SKILL.md"):
            self.assertNotIn(name, source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
