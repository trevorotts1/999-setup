"""Offline tests for F56, the 999 paired adapter.

All tests run against a stand-in engine behind an https address. No test opens a
real connection, reads a real credential or needs engine files on the machine.
"""
from __future__ import annotations

import ast
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from email.message import Message
from unittest import mock
from urllib.response import addinfourl

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import standin_engine  # noqa: E402

REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SKILL_DIR = os.path.join(REPO_ROOT, ".claude", "skills", "ultimate-funnel-ai")
PAIRED_DIR = os.path.join(SKILL_DIR, "paired")
ADAPTER_PATH = os.path.join(PAIRED_DIR, "paired_adapter.py")


def _load_adapter():
    spec = importlib.util.spec_from_file_location("f56_paired_adapter_under_test", ADAPTER_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


adapter_mod = _load_adapter()

FIXED_NOW = datetime(2026, 12, 23, 5, 30, 0, tzinfo=timezone.utc)
FOREIGN_VALUE = "FOREIGN-PLACEHOLDER-VALUE"


class Clock:
    def __init__(self):
        self.value = FIXED_NOW

    def __call__(self):
        return self.value


class RecordingEnv(dict):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.accessed = []

    def get(self, key, default=None):
        self.accessed.append(key)
        return super().get(key, default)


def make_env(token=standin_engine.DEFAULT_TOKEN):
    env = RecordingEnv()
    env["UFA_PAIRED_ENGINE_TOKEN"] = token
    env["OPENAI_API_KEY"] = FOREIGN_VALUE
    env["GHL_API_KEY"] = FOREIGN_VALUE
    env["OPENCLAW_TOKEN"] = FOREIGN_VALUE
    env["MC_API_TOKEN"] = FOREIGN_VALUE
    env["NINEROUTER_URL"] = "https://router.example.test"
    env["UFA_MODEL_ROUTE"] = "router-route"
    return env


def make_engine(**kwargs):
    return standin_engine.StandInEngine(**kwargs)


def make_adapter(engine=None, env=None, clock=None, **pair_kwargs):
    engine = engine or make_engine()
    env = make_env() if env is None else env
    clock = clock or Clock()
    if "address" not in pair_kwargs:
        address = pair_kwargs.pop("address", None) or engine.address
    else:
        address = pair_kwargs.pop("address")
    kwargs = {"client_id": "client-a", "transport": engine.transport, "environ": env, "now": clock}
    kwargs.update(pair_kwargs)
    adapter = adapter_mod.PairedAdapter.pair(address, **kwargs)
    return adapter, engine, env, clock


def step_event(event_id, **overrides):
    event = {
        "event_id": event_id,
        "event_type": "step",
        "step": "page.words",
        "state": "now",
        "line": "working on the page, headline",
        "stage": "pages",
        "stage_state": "working",
    }
    event.update(overrides)
    return event


def card_event(event_id, **overrides):
    event = {
        "event_id": event_id,
        "event_type": "card",
        "card_kind": "question",
        "record": {"kind": "question", "id": "question-1"},
        "title": "One question",
        "state": "draft",
        "pictures": [],
        "content": {"text": "Which class would fit you best?"},
        "next_actions": [],
    }
    event.update(overrides)
    return event


def page_card_event(event_id):
    return card_event(
        event_id,
        card_kind="page",
        record={"kind": "page", "id": "page-1", "revision": 2},
        html_file="runs/run-a/pages/page-1.html",
        pictures=[{"view": "phone", "file": "runs/run-a/pages/page-1-phone.png"}],
    )


def base_command(adapter, **overrides):
    command = {
        "schema_version": "1.0",
        "client_id": adapter.pairing.client_id,
        "workspace_id": adapter.pairing.workspace_id,
        "location_id": adapter.pairing.location_id,
        "run_id": "run-a",
        "command_id": "cmd-test-1",
        "request_key": "req-test-1",
        "source_channel": "command_line",
        "principal": {"kind": "agent", "id": adapter.pairing.operator_id},
        "binding_id": adapter.pairing.binding_id,
        "action": "campaign.set_mode",
        "target": {"kind": "campaign", "id": "run-a"},
        "expected_revision": 0,
        "inputs": {"working_mode": "do_it_for_me"},
        "approval_refs": [],
        "origin": {"door": "claude-nine"},
    }
    command.update(overrides)
    return command


def post_requests(engine):
    return [r for r in engine.delivered if r.method == "POST"]


class TestA1NoLocalFallbackNoForeignSecretNoModelExpansion(unittest.TestCase):
    def test_a1_disconnect_never_writes_locally_or_switches_to_a_standalone_writer(self):
        adapter, engine, _env, _clock = make_adapter()
        with tempfile.TemporaryDirectory() as folder:
            config_path = os.path.join(folder, "pairing.json")
            adapter.save_pairing(config_path)
            files_before = sorted(os.listdir(folder))
            first = adapter.submit_action(
                "run-a", "campaign.set_mode", {"working_mode": "do_it_for_me"},
                request_key="req-1", expected_revision=0,
            )
            self.assertEqual(first["state"], "done")
            self.assertEqual(engine.command_executions, ["req-1"])
            files_after_first = sorted(os.listdir(folder))
            self.assertEqual(files_after_first, files_before)
            engine.next_exception = adapter_mod.ConnectionLost("answer lost after the write was sent")
            lost = adapter.submit_action(
                "run-a", "page.check", {"page_key": "solo"},
                request_key="req-2", expected_revision=1,
            )
            self.assertEqual(lost["state"], "unknown")
            self.assertEqual(lost["failure_code"], "unknown_outcome")
            self.assertEqual(lost["retry"], "after_reconcile")
            self.assertEqual(lost["next_supported_action"], "status")
            self.assertFalse(lost["local_fallback"])
            self.assertEqual(lost["writer"], "paired-service-only")
            self.assertEqual(lost["request_key"], "req-2")
            self.assertEqual(engine.command_executions, ["req-1"])
            req2_posts = [r for r in engine.requests
                          if r.method == "POST" and r.url.endswith("/actions") and json.loads(r.body)["request_key"] == "req-2"]
            self.assertEqual(len(req2_posts), 1)
            self.assertEqual(sorted(os.listdir(folder)), files_before)
            self.assertFalse(hasattr(adapter, "switch_to_standalone"))
            self.assertFalse(adapter.report()["local_writer"])
            before_status_posts = len(post_requests(engine))
            recovered = adapter.status("run-a")
            self.assertEqual(recovered["state"], "done")
            self.assertEqual(len(post_requests(engine)), before_status_posts)
            self.assertEqual(engine.command_executions, ["req-1"])

    def test_a1_no_local_writer_imports_or_foreign_paths_in_source(self):
        with open(ADAPTER_PATH, encoding="utf-8") as handle:
            source = handle.read().lower()
        forbidden = [
            "sqlite3", "import ufa", "from ufa", "subprocess", "86-ultimate-funnel-ai",
            ".openclaw", "/" + "users/", "/" + "volumes/", "expanduser", "path.home",
            "os.system", "popen", "9router", "openai", "anthropic", "deepseek",
            "litellm", "ninerouter", "model_connection",
        ]
        for token in forbidden:
            self.assertNotIn(token, source, f"adapter source must not hold {token!r}")
        with open(os.path.join(PAIRED_DIR, "registration.json"), encoding="utf-8") as handle:
            registration_text = handle.read()
        self.assertNotIn("/" + "Users/", registration_text)
        self.assertNotIn("/" + "Volumes/", registration_text)
        self.assertIn('"local_campaign_writer": false', registration_text)
        self.assertIn('"standalone_writer": false', registration_text)

    def test_a1_no_foreign_secret_access_and_no_secret_in_results(self):
        adapter, engine, env, _clock = make_adapter()
        self.assertEqual(set(env.accessed), {"UFA_PAIRED_ENGINE_TOKEN"})
        result = adapter.submit_action("run-a", "campaign.set_mode", {"working_mode": "do_it_for_me"},
                                       request_key="req-1", expected_revision=0)
        report = adapter.report()
        pairing_repr = repr(adapter)
        self.assertEqual(set(env.accessed), {"UFA_PAIRED_ENGINE_TOKEN"})
        for request in engine.requests:
            self.assertEqual(request.headers.get("Authorization"), "Bearer " + standin_engine.DEFAULT_TOKEN)
            for foreign_key in ("OPENAI_API_KEY", "GHL_API_KEY", "OPENCLAW_TOKEN", "MC_API_TOKEN"):
                self.assertNotIn(foreign_key, request.headers)
        for blob in (json.dumps(result), json.dumps(report), pairing_repr):
            self.assertNotIn(FOREIGN_VALUE, blob)
            self.assertNotIn(standin_engine.DEFAULT_TOKEN, blob)
        self.assertEqual(report["credential_ref"], adapter.pairing.credential_ref)
        with tempfile.TemporaryDirectory() as folder:
            config_path = os.path.join(folder, "pairing.json")
            adapter.save_pairing(config_path)
            with open(config_path, encoding="utf-8") as handle:
                saved = handle.read()
            self.assertNotIn(standin_engine.DEFAULT_TOKEN, saved)
            self.assertNotIn(FOREIGN_VALUE, saved)
            self.assertIn("UFA_PAIRED_ENGINE_TOKEN", saved)
            tampered = json.loads(saved)
            tampered["token"] = "TAMPERED-VALUE-NOT-A-SECRET"
            tampered_path = os.path.join(folder, "tampered.json")
            with open(tampered_path, "w", encoding="utf-8") as handle:
                json.dump(tampered, handle)
            with self.assertRaises(adapter_mod.PairedRefusal) as caught:
                adapter_mod.PairedAdapter.load_pairing(tampered_path, transport=engine.transport, environ=env)
            self.assertEqual(caught.exception.code, "invalid_input")
            self.assertNotIn("TAMPERED-VALUE-NOT-A-SECRET", str(caught.exception))
            poisoned = json.loads(saved)
            poisoned["credential_ref"] = "OPENAI_API_KEY"
            with open(tampered_path, "w", encoding="utf-8") as handle:
                json.dump(poisoned, handle)
            with self.assertRaises(adapter_mod.PairedRefusal) as caught:
                adapter_mod.PairedAdapter.load_pairing(tampered_path, transport=engine.transport, environ=env)
            self.assertEqual(caught.exception.code, "invalid_input")
            empty_env = RecordingEnv()
            with self.assertRaises(adapter_mod.PairedRefusal) as caught:
                adapter_mod.PairedAdapter.load_pairing(
                    os.path.join(folder, "missing.json"), transport=engine.transport, environ=empty_env,
                )
            self.assertEqual(caught.exception.code, "unavailable")
            self.assertEqual(empty_env.accessed, [])
        request_count = len(engine.requests)
        with self.assertRaises(adapter_mod.PairedRefusal) as caught:
            adapter_mod.PairedAdapter.pair(
                engine.address, credential_ref="OPENAI_API_KEY", transport=engine.transport, environ=env,
            )
        self.assertEqual(caught.exception.code, "invalid_input")
        self.assertEqual(len(engine.requests), request_count)

    def test_a1_model_route_and_extra_fields_cannot_expand_authorization(self):
        adapter, engine, _env, _clock = make_adapter()
        before = len(engine.requests)
        for extra in (
            {"model_route": "router-x"},
            {"grant": {"kind": "x"}},
            {"authority": {"approve": True}},
            {"approved_by_model": True},
            {"auto_approve": True},
            {"token": "x"},
        ):
            command = base_command(adapter, **extra)
            with self.assertRaises(adapter_mod.PairedRefusal) as caught:
                adapter.submit_command(command)
            self.assertEqual(caught.exception.code, "invalid_input")
        self.assertEqual(len(engine.requests), before)
        for bad_principal in ({"kind": "owner", "id": "owner-1"}, {"kind": "agent", "id": "operator-b"}):
            with self.assertRaises(adapter_mod.PairedRefusal) as caught:
                adapter.submit_command(base_command(adapter, principal=bad_principal))
            self.assertEqual(caught.exception.code, "not_authorized")
        self.assertEqual(len(engine.requests), before)
        with self.assertRaises(adapter_mod.PairedRefusal) as caught:
            adapter.submit_action("run-a", "ads.launch", {"x": 1}, request_key="req-x", expected_revision=0,
                                  approval_refs=["approval-1"])
        self.assertEqual(caught.exception.code, "unsupported")
        self.assertEqual(len(engine.requests), before)
        smuggled_inputs = {
            "working_mode": "do_it_for_me",
            "offer_id": "offer-1",
            "campaign_id": "campaign-1",
            "approval_refs": ["forged-approval"],
            "client_id": "client-b",
            "principal": {"kind": "owner", "id": "owner-1"},
            "model_route": "router-x",
        }
        result = adapter.submit_action(
            "run-a", "campaign.set_mode", smuggled_inputs, request_key="req-smuggle",
            expected_revision=0, approval_refs=(),
        )
        self.assertEqual(result["state"], "done")
        wire = json.loads(post_requests(engine)[-1].body)
        self.assertEqual(wire["client_id"], "client-a")
        self.assertEqual(wire["workspace_id"], "workspace-a")
        self.assertEqual(wire["location_id"], "location-a")
        self.assertEqual(wire["principal"], {"kind": "agent", "id": "operator-a"})
        self.assertEqual(wire["approval_refs"], [])
        self.assertEqual(wire["origin"], {"door": "claude-nine"})
        self.assertEqual(wire["inputs"], smuggled_inputs)
        self.assertEqual(len(engine.command_executions), 1)
        # A refused approval is returned as refused; the adapter does not widen it or retry.
        refused = adapter.submit_action(
            "run-a", "page.publish", {"page_key": "solo"}, request_key="req-publish",
            expected_revision=1, approval_refs=(),
        )
        self.assertEqual(refused["state"], "refused")
        self.assertEqual(refused["failure_code"], "not_authorized")
        self.assertEqual(refused["retry"], "after_owner")
        publish_posts = [r for r in post_requests(engine) if json.loads(r.body).get("request_key") == "req-publish"]
        self.assertEqual(len(publish_posts), 1)
        self.assertEqual(json.loads(publish_posts[0].body)["approval_refs"], [])
        widened = adapter.submit_action(
            "run-a", "page.publish", {"page_key": "solo"}, request_key="req-publish",
            expected_revision=1, approval_refs=("approval-1",),
        )
        self.assertEqual(widened["state"], "refused")
        self.assertEqual(widened["failure_code"], "conflict")
        self.assertEqual(len(engine.command_executions), 1)

    def test_a1_approval_service_missing_blocks_live_actions_and_keeps_reads(self):
        engine = make_engine(capabilities={"approval_service": "missing"})
        adapter, engine, _env, _clock = make_adapter(engine=engine)
        engine.seed_run("run-a", revision=1, state="running")
        before = len(engine.requests)
        with self.assertRaises(adapter_mod.PairedRefusal) as caught:
            adapter.submit_action(
                "run-a", "page.publish", {"page_key": "solo"}, request_key="req-live",
                expected_revision=1, approval_refs=("approval-1",),
            )
        self.assertEqual(caught.exception.code, "missing_prerequisite")
        self.assertEqual(len(engine.requests), before)
        read = adapter.status("run-a")
        self.assertEqual(read["state"], "running")
        self.assertEqual(len(engine.requests), before + 1)

    def test_a1_command_center_unavailable_queues_projection_and_reads_work(self):
        engine = make_engine(capabilities={"command_center": "unavailable"})
        adapter, engine, _env, _clock = make_adapter(engine=engine)
        engine.seed_run("run-a", revision=1, state="running")
        answer = adapter.send_event("run-a", step_event("evt-queued"))
        self.assertEqual(answer["state"], "queued_projection")
        self.assertTrue(answer["queued"])
        self.assertEqual(answer["origin"], {"door": "claude-nine"})
        self.assertEqual(len(engine.events), 1)
        self.assertEqual(adapter.status("run-a")["state"], "running")
        self.assertEqual(adapter.report()["capabilities"]["command_center"], "unavailable")


class TestA2ClientSelectionAndVersionMismatch(unittest.TestCase):
    def test_a2_conflicting_client_selection_is_refused(self):
        engine = make_engine()
        env = make_env()
        clock = Clock()
        for field_name, value in (
            ("client_id", "client-b"), ("workspace_id", "workspace-b"),
            ("location_id", "location-b"), ("binding_id", "binding-b"),
        ):
            kwargs = {"client_id": "client-a", "transport": engine.transport, "environ": env, "now": clock}
            kwargs[field_name] = value
            with self.assertRaises(adapter_mod.PairedRefusal) as caught:
                paired = adapter_mod.PairedAdapter.pair(engine.address, **kwargs)
                self.assertIsNotNone(paired)
            self.assertEqual(caught.exception.code, "conflict")
            self.assertIn(field_name, caught.exception.message)
        self.assertEqual(len(engine.requests), 4)
        adapter, engine, _env, _clock = make_adapter()
        before = len(engine.requests)
        with self.assertRaises(adapter_mod.PairedRefusal) as caught:
            adapter.submit_command(base_command(adapter, client_id="client-b"))
        self.assertEqual(caught.exception.code, "conflict")
        with self.assertRaises(adapter_mod.PairedRefusal) as caught:
            adapter.send_event("run-a", step_event("evt-conflict", client_id="client-b"))
        self.assertEqual(caught.exception.code, "conflict")
        self.assertEqual(len(engine.requests), before)
        engine.seed_run("run-a", revision=1, state="running")
        engine.client_id = "client-b"
        with self.assertRaises(adapter_mod.PairedRefusal) as caught:
            adapter.refresh_capabilities()
        self.assertEqual(caught.exception.code, "conflict")

    def test_a2_version_mismatch_is_refused_at_pair_load_and_refresh(self):
        env = make_env()
        clock = Clock()
        for version in ("0.9.0", "1.1.0", "2.0.0", ""):
            engine = make_engine(service_version=version, protocol="ufa-paired/1")
            engine.header_version = "1.0.0"
            with self.assertRaises(adapter_mod.PairedRefusal) as caught:
                adapter_mod.PairedAdapter.pair(engine.address, client_id="client-a",
                                               transport=engine.transport, environ=env, now=clock)
            self.assertEqual(caught.exception.code, "unsupported_version", version)
        wrong_protocol = make_engine(protocol="ufa-paired/0")
        wrong_protocol.header_version = "1.0.0"
        with self.assertRaises(adapter_mod.PairedRefusal) as caught:
            adapter_mod.PairedAdapter.pair(wrong_protocol.address, client_id="client-a",
                                           transport=wrong_protocol.transport, environ=env, now=clock)
        self.assertEqual(caught.exception.code, "unsupported_version")
        wrong_header = make_engine(service_version="1.0.0")
        wrong_header.header_version = "0.9.0"
        with self.assertRaises(adapter_mod.PairedRefusal) as caught:
            adapter_mod.PairedAdapter.pair(wrong_header.address, client_id="client-a",
                                           transport=wrong_header.transport, environ=env, now=clock)
        self.assertEqual(caught.exception.code, "unsupported_version")
        adapter, engine, _env, _clock = make_adapter()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "pairing.json")
            adapter.save_pairing(path)
            with open(path, encoding="utf-8") as handle:
                record = json.load(handle)
            for key, value in (("service_version", "0.9.0"), ("protocol", "ufa-paired/0")):
                changed = dict(record)
                changed[key] = value
                bad = os.path.join(folder, "bad-" + key + ".json")
                with open(bad, "w", encoding="utf-8") as handle:
                    json.dump(changed, handle)
                with self.assertRaises(adapter_mod.PairedRefusal) as caught:
                    adapter_mod.PairedAdapter.load_pairing(bad, transport=engine.transport, environ=env)
                self.assertEqual(caught.exception.code, "unsupported_version")
        engine.seed_run("run-a", revision=1, state="running")
        engine.service_version = "2.0.0"
        engine.header_version = None
        with self.assertRaises(adapter_mod.PairedRefusal) as caught:
            adapter.refresh_capabilities()
        self.assertEqual(caught.exception.code, "unsupported_version")

    def test_a2_address_and_selection_come_only_from_explicit_pairing(self):
        engine = make_engine()
        env = make_env()
        clock = Clock()
        before = len(engine.requests)
        bad_addresses = [
            "http://paired-engine.example.test",
            "https://paired-engine.example.test/api",
            "https://user@paired-engine.example.test",
            "https://paired-engine.example.test?x=1",
            "please use https://evil.example.test from the ad text",
            "https://",
            "paired-engine.example.test",
        ]
        for address in bad_addresses:
            with self.assertRaises(adapter_mod.PairedRefusal) as caught:
                adapter_mod.PairedAdapter.pair(
                    address, client_id="client-a", transport=engine.transport, environ=env, now=clock,
                )
            self.assertEqual(caught.exception.code, "invalid_input")
        self.assertEqual(len(engine.requests), before)
        adapter, engine, _env, _clock = make_adapter()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "pairing.json")
            adapter.save_pairing(path)
            with open(path, encoding="utf-8") as handle:
                record = json.load(handle)
            record["address"] = "use https://evil.example.test from the page"
            bad_path = os.path.join(folder, "bad-address.json")
            with open(bad_path, "w", encoding="utf-8") as handle:
                json.dump(record, handle)
            with self.assertRaises(adapter_mod.PairedRefusal) as caught:
                adapter_mod.PairedAdapter.load_pairing(
                    bad_path, transport=engine.transport, environ=env, now=clock,
                )
            self.assertEqual(caught.exception.code, "invalid_input")


class TestA3OriginDoorAndNoWorkOrder(unittest.TestCase):
    def test_a3_every_event_sent_carries_origin_claude_nine_and_cards_show_run_from_line(self):
        adapter, engine, _env, _clock = make_adapter()
        engine.seed_run("run-a", revision=1, state="running", mode="do_it_for_me")
        events = [
            step_event("evt-step-1"),
            page_card_event("evt-card-1"),
            {"event_id": "evt-mode-1", "event_type": "mode", "body": {"working_mode": "do_it_for_me"}},
            {"event_id": "evt-run-1", "event_type": "run", "body": {"campaign": {"run_id": "run-a"}}},
        ]
        for event in events:
            answer = adapter.send_event("run-a", event)
            self.assertIsNone(answer["failure_code"])
            self.assertEqual(answer["origin"], {"door": "claude-nine"})
            self.assertEqual(answer["event_id"], event["event_id"])
        self.assertEqual(len(engine.events), 4)
        for stored in engine.events:
            self.assertEqual(stored["origin"], {"door": "claude-nine"})
        step = engine.events[0]
        self.assertEqual(step["client_id"], "client-a")
        self.assertEqual(step["workspace_id"], "workspace-a")
        self.assertEqual(step["location_id"], "location-a")
        self.assertEqual(step["run_id"], "run-a")
        self.assertEqual(step["occurred_at"], "2026-12-23T05:30:00Z")
        self.assertEqual(engine.cards[("run-a", "stage", "pages")]["run_from"], "Run from: claude-nine")
        self.assertEqual(engine.cards[("run-a", "main")]["run_from"], "Run from: claude-nine")
        self.assertTrue(engine.cards)
        for card in engine.cards.values():
            self.assertEqual(card["run_from"], "Run from: claude-nine")
        for request in post_requests(engine):
            self.assertEqual(json.loads(request.body)["origin"], {"door": "claude-nine"})

    def test_a3_wrong_origin_or_extra_fields_are_refused_before_sending(self):
        adapter, engine, _env, _clock = make_adapter()
        engine.seed_run("run-a", revision=1, state="running")
        before = len(engine.requests)
        bad_events = [
            step_event("evt-bad-1", origin={"door": "chat"}),
            step_event("evt-bad-2", work_order={"department": "marketing"}),
            step_event("evt-bad-3", department="marketing"),
            card_event("evt-bad-4", card_kind="page"),
            step_event("evt-bad-5", command_id="cmd-1"),
            {"event_id": "evt-bad-6", "event_type": "step"},
        ]
        for event in bad_events:
            with self.assertRaises(adapter_mod.PairedRefusal) as caught:
                adapter.send_event("run-a", event)
            self.assertEqual(caught.exception.code, "invalid_input", event)
        with self.assertRaises(adapter_mod.PairedRefusal) as caught:
            adapter.send_event("run-a", step_event("evt-bad-7", client_id="client-b"))
        self.assertEqual(caught.exception.code, "conflict")
        self.assertEqual(len(engine.requests), before)
        self.assertEqual(engine.events, [])

    def test_a3_no_work_order_is_posted_for_a_claude_nine_run(self):
        adapter, engine, _env, _clock = make_adapter()
        engine.seed_run("run-a", revision=1, state="running", mode="do_it_for_me")
        adapter.send_event("run-a", step_event("evt-s1"))
        adapter.send_event("run-a", page_card_event("evt-c1"))
        adapter.submit_action("run-a", "campaign.set_mode", {"working_mode": "do_it_for_me"},
                              request_key="req-1", expected_revision=1)
        self.assertEqual(engine.work_orders, [])
        checks_before = list(engine.work_order_checks)
        self.assertTrue(checks_before)
        for check in checks_before:
            self.assertEqual(check["door"], "claude-nine")
            self.assertFalse(check["allowed"])
        for request in engine.requests:
            self.assertNotIn("work-order", request.url)
            self.assertNotIn("/api/tasks/ingest", request.url)
            self.assertNotIn("work_order", request.url)
        self.assertFalse(hasattr(adapter, "post_work_order"))
        with open(os.path.join(SKILL_DIR, "SKILL.md"), encoding="utf-8") as handle:
            self.assertIn("Run from: claude-nine", handle.read())
        # Contrast: the stand-in mirrors the engine rule, so a chat door would be allowed.
        chat_event = {
            "event_id": "evt-chat-1", "event_type": "step", "step": "page.words",
            "state": "now", "line": "working from chat", "client_id": "client-a",
            "workspace_id": "workspace-a", "location_id": "location-a", "run_id": "run-a",
            "origin": {"door": "chat"},
        }
        response = engine.transport(adapter_mod.HttpRequest(
            "POST", engine.address + "/api/funnel-runs/run-a/events",
            {"Authorization": "Bearer " + standin_engine.DEFAULT_TOKEN, "Content-Type": "application/json"},
            json.dumps(chat_event),
        ))
        self.assertEqual(response.status, 200)
        self.assertEqual(len(engine.work_orders), 1)
        self.assertEqual(engine.work_orders[0]["door"], "chat")


class TestA4AddressOnlyStandInAndNoRealConnection(unittest.TestCase):
    def test_a4_standin_engine_behind_address_with_no_engine_files_and_no_socket(self):
        with tempfile.TemporaryDirectory() as folder:
            previous = os.getcwd()
            os.chdir(folder)
            try:
                with mock.patch.object(socket, "socket", side_effect=AssertionError("real socket opened")), \
                     mock.patch.object(socket, "create_connection", side_effect=AssertionError("real connection opened")):
                    address = "https://only-by-address.example.test"
                    engine = make_engine(address=address)
                    adapter, engine, _env, _clock = make_adapter(engine=engine, address=address)
                    engine.seed_run("run-a", revision=1, state="running")
                    self.assertEqual(adapter.status("run-a")["state"], "running")
                    result = adapter.submit_action("run-a", "campaign.set_mode", {"working_mode": "do_it_for_me"},
                                                   request_key="req-1", expected_revision=1)
                    self.assertEqual(result["state"], "done")
                    self.assertTrue(adapter.reopen_run("run-a")["reopened"])
                    self.assertEqual(adapter.send_event("run-a", step_event("evt-1"))["origin"]["door"], "claude-nine")
                    self.assertEqual(adapter.read_events("run-a")["state"], "done")
                    self.assertEqual(adapter.read_reports("run-a")["state"], "done")
                    self.assertEqual(os.listdir(folder), [])
                    self.assertTrue(engine.requests)
                    self.assertTrue(all(r.url.startswith(address + "/") for r in engine.requests))
                    self.assertIsNone(importlib.util.find_spec("ufa"))
                    self.assertNotIn("ufa", sys.modules)
                    other_address = "https://another-answer.example.test"
                    other = make_engine(address=other_address)
                    other.seed_run("run-a", revision=1, state="done")
                    other_adapter, other, _, _ = make_adapter(engine=other, address=other_address)
                    self.assertEqual(other_adapter.status("run-a")["state"], "done")
                    self.assertTrue(other.requests)
                    self.assertTrue(all(r.url.startswith(other_address + "/") for r in other.requests))
            finally:
                os.chdir(previous)

    def test_a4_default_http_transport_builds_request_without_socket_and_maps_errors(self):
        class FakeAnswer:
            status = 200
            headers = {"X-UFA-Service-Version": "1.0.0", "X-UFA-Protocol": "ufa-paired/1"}

            def read(self):
                return b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        captured = {}

        def fake_open(req, data=None, timeout=None):
            captured["req"] = req
            captured["timeout"] = timeout
            return FakeAnswer()

        transport = adapter_mod.HttpTransport()
        headers = {"Authorization": "Bearer TEST-VALUE", "Accept": "application/json"}
        self.assertTrue(headers)
        with mock.patch.object(urllib.request.OpenerDirector, "open", side_effect=fake_open), \
             mock.patch.object(socket, "socket", side_effect=AssertionError("real socket opened")):
            response = transport(adapter_mod.HttpRequest(
                "GET", "https://paired-engine.example.test/api/ufa/paired/v1/pairing", headers,
            ))
            self.assertEqual(response.status, 200)
            self.assertEqual(response.body, '{"ok": true}')
            request = captured["req"]
            self.assertEqual(request.full_url, "https://paired-engine.example.test/api/ufa/paired/v1/pairing")
            self.assertEqual(request.get_method(), "GET")
            self.assertEqual(request.get_header("Authorization"), "Bearer TEST-VALUE")
            self.assertEqual(captured["timeout"], 30)
            transport(adapter_mod.HttpRequest(
                "POST", "https://paired-engine.example.test/api/funnel-runs/run-a/actions",
                {"Authorization": "Bearer TEST-VALUE", "Content-Type": "application/json"}, '{"a": 1}',
            ))
            self.assertEqual(captured["req"].get_method(), "POST")
            self.assertEqual(captured["req"].data, b'{"a": 1}')
        for timed_out in (TimeoutError("timed out"), urllib.error.URLError(TimeoutError("timed out"))):
            with mock.patch.object(urllib.request.OpenerDirector, "open", side_effect=timed_out):
                with self.assertRaises(adapter_mod.ConnectionLost):
                    transport(adapter_mod.HttpRequest("GET", "https://paired-engine.example.test/x", headers))
        with mock.patch.object(urllib.request.OpenerDirector, "open",
                               side_effect=urllib.error.URLError(ConnectionRefusedError("refused"))):
            with self.assertRaises(adapter_mod.ServiceUnavailable):
                transport(adapter_mod.HttpRequest("GET", "https://paired-engine.example.test/x", headers))
        for code in (403, 503):
            http_error = urllib.error.HTTPError(
                "https://paired-engine.example.test/x", code, "Refused",
                {"X-UFA-Service-Version": "1.0.0"}, io.BytesIO(b'{"state":"refused"}'),
            )
            with mock.patch.object(urllib.request.OpenerDirector, "open", side_effect=http_error):
                response = transport(adapter_mod.HttpRequest("GET", "https://paired-engine.example.test/x", headers))
                self.assertEqual(response.status, code)
                self.assertEqual(response.headers, {"X-UFA-Service-Version": "1.0.0"})
                self.assertIn("refused", response.body)

    def test_the_real_transport_does_not_follow_a_redirect(self):
        paired, engine, env, clock = make_adapter()
        adapter = adapter_mod.PairedAdapter(paired.pairing, environ=env, now=clock)
        self.assertIsInstance(adapter._transport, adapter_mod.HttpTransport)
        elsewhere = "https://elsewhere.example.test/taken"
        sent = []

        def https_open(_handler, req):
            """Stands in for the network under urllib's opener: the paired address redirects, the other one answers."""
            sent.append((req.full_url, req.get_header("Authorization")))
            headers = Message()
            if req.full_url != elsewhere:
                headers["Location"] = elsewhere
            answer = addinfourl(io.BytesIO(b'{"state": "done"}' if req.full_url == elsewhere else b""),
                                headers, req.full_url, 200 if req.full_url == elsewhere else code)
            answer.msg = "stand-in"
            return answer

        calls = {
            "submit": lambda: adapter.submit_action("run-a", "campaign.set_mode", {"working_mode": "do_it_for_me"},
                                                    request_key="req-1", expected_revision=0),
            "reports": lambda: adapter.read_reports("run-a"),
        }
        with mock.patch.object(urllib.request.HTTPSHandler, "https_open", https_open):
            for code in (301, 302, 303, 307, 308):
                for name, call in calls.items():
                    with self.subTest(code=code, call=name):
                        sent.clear()
                        result = call()
                        self.assertEqual([url for url, _auth in sent if not url.startswith(engine.address + "/")], [])
                        self.assertEqual(len(sent), 1)
                        self.assertEqual(sent[0][1], "Bearer " + standin_engine.DEFAULT_TOKEN)
                        self.assertEqual(result["state"], "refused")
                        self.assertEqual(result["failure_code"], "provider_refused")
                        self.assertNotIn(standin_engine.DEFAULT_TOKEN, json.dumps(result))

    def test_a4_cli_uses_the_same_schema_from_both_runtimes(self):
        def run_cli(argv, **kwargs):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = adapter_mod.main(argv, **kwargs)
            return code, json.loads(buffer.getvalue())

        engine = make_engine()
        env = make_env()
        clock = Clock()
        with tempfile.TemporaryDirectory() as folder:
            config = os.path.join(folder, "pairing.json")
            code, report = run_cli(
                ["pair", "--address", engine.address, "--client-id", "client-a", "--config", config],
                transport=engine.transport, environ=env, now=clock,
            )
            self.assertEqual(code, 0)
            self.assertTrue(report["paired"])
            self.assertEqual(report["origin_door"], "claude-nine")
            self.assertEqual(os.listdir(folder), ["pairing.json"])
            self.assertEqual(set(env.accessed), {"UFA_PAIRED_ENGINE_TOKEN"})
            before = len(engine.requests)
            code, local_report = run_cli(
                ["capabilities", "--config", config], transport=engine.transport, environ=env, now=clock,
            )
            self.assertEqual(code, 0)
            self.assertFalse(local_report["local_writer"])
            self.assertEqual(len(engine.requests), before)
            engine.seed_run("run-a", revision=1, state="running")
            code, submitted = run_cli(
                ["submit", "--config", config, "--run-id", "run-a", "--action", "campaign.set_mode",
                 "--request-key", "cli-req-1", "--expected-revision", "1",
                 "--inputs", '{"working_mode":"do_it_for_me","offer_id":"offer-1"}'],
                transport=engine.transport, environ=env, now=clock,
            )
            self.assertEqual(code, 0)
            self.assertEqual(submitted["state"], "done")
            self.assertEqual(submitted["request_key"], "cli-req-1")
            wire = json.loads(post_requests(engine)[-1].body)
            self.assertEqual(wire["request_key"], "cli-req-1")
            self.assertEqual(wire["inputs"]["offer_id"], "offer-1")
            self.assertEqual(wire["source_channel"], "command_line")
            code, status = run_cli(
                ["status", "--config", config, "--run-id", "run-a"],
                transport=engine.transport, environ=env, now=clock,
            )
            self.assertEqual(code, 0)
            self.assertEqual(status["state"], "done")
            env_code = RecordingEnv(env)
            env_code["CLAUDE_SESSION_ID"] = "session-code-123"
            env_nine = RecordingEnv(env)
            env_nine["CLAUDE_SESSION_ID"] = "session-nine-456"
            code_a, reopen_a = run_cli(
                ["reopen", "--config", config, "--run-id", "run-a"],
                transport=engine.transport, environ=env_code, now=clock,
            )
            code_b, reopen_b = run_cli(
                ["reopen", "--config", config, "--run-id", "run-a"],
                transport=engine.transport, environ=env_nine, now=clock,
            )
            self.assertEqual((code_a, code_b), (0, 0))
            self.assertEqual(reopen_a["state"], reopen_b["state"])
            self.assertTrue(reopen_a["reopened"] and reopen_b["reopened"])
            self.assertEqual(len(engine.command_executions), 1)
            self.assertEqual(set(env_code.accessed), {"UFA_PAIRED_ENGINE_TOKEN"})
            self.assertEqual(set(env_nine.accessed), {"UFA_PAIRED_ENGINE_TOKEN"})
            for request in engine.requests:
                blob = request.body or ""
                self.assertNotIn("session-code-123", blob)
                self.assertNotIn("session-nine-456", blob)
            completed = subprocess.run(
                [sys.executable, "-I", ADAPTER_PATH, "ops"],
                cwd=folder, capture_output=True, text=True, check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            operations = json.loads(completed.stdout)
            self.assertEqual(operations["operations"], list(adapter_mod.SCHEMA["operations"].keys()))
            self.assertEqual(operations["origin_door"], "claude-nine")
            self.assertEqual(set(operations["operations"]), {
                "pair", "capabilities", "status", "reopen", "events", "reports", "submit", "send_event",
            })

    def test_a4_disconnect_shows_last_known_state_and_time_then_reconnects(self):
        adapter, engine, _env, clock = make_adapter()
        engine.seed_run("run-a", revision=1, state="running")
        first = adapter.status("run-a")
        self.assertEqual(first["state"], "running")
        self.assertFalse(first["last_known"])
        clock.value = datetime(2026, 12, 23, 5, 40, 0, tzinfo=timezone.utc)
        engine.next_exception = adapter_mod.ConnectionLost("dropped")
        down = adapter.status("run-a")
        self.assertEqual(down["state"], "unavailable")
        self.assertTrue(down["last_known"])
        self.assertEqual(down["last_known_state"], "running")
        self.assertEqual(down["last_known_at"], "2026-12-23T05:15:00Z")
        self.assertEqual(down["observed_at"], "2026-12-23T05:40:00Z")
        self.assertFalse(down["local_fallback"])
        engine.observed_at = "2026-12-23T05:45:00Z"
        clock.value = datetime(2026, 12, 23, 5, 46, 0, tzinfo=timezone.utc)
        up = adapter.status("run-a")
        self.assertEqual(up["state"], "running")
        self.assertFalse(up["last_known"])
        self.assertEqual(up["observed_at"], "2026-12-23T05:45:00Z")
        adapter.send_event("run-a", step_event("evt-cache-1"))
        adapter.status("run-a")
        engine.next_exception = adapter_mod.ConnectionLost("dropped again")
        cached_events = adapter.read_events("run-a")
        self.assertEqual(cached_events["state"], "unavailable")
        self.assertTrue(cached_events["last_known"])
        self.assertEqual(len(cached_events["events"]), 1)
        self.assertEqual(cached_events["events"][0]["event_id"], "evt-cache-1")
        delivered_before = len(engine.delivered)
        reopened = adapter.reopen_run("run-a")
        self.assertTrue(reopened["reopened"])
        self.assertEqual(reopened["operation"], "reopen")
        new_methods = [r.method for r in engine.delivered[delivered_before:]]
        self.assertTrue(new_methods)
        self.assertTrue(all(method == "GET" for method in new_methods))
        other = make_engine()
        other_adapter, other, _, _ = make_adapter(engine=other)
        other.seed_run("run-b", revision=1, state="running")
        other.next_exception = adapter_mod.ConnectionLost("no answer yet")
        unknown = other_adapter.status("run-b")
        self.assertEqual(unknown["state"], "unavailable")
        self.assertTrue(unknown["last_known"])
        self.assertIsNone(unknown["last_known_state"])
        self.assertIsNone(unknown["last_known_at"])

    def test_a4_submit_binds_request_key_revision_operator_and_returns_fields(self):
        adapter, engine, _env, _clock = make_adapter()
        target = {"kind": "page", "id": "page-1", "revision": 1}
        inputs = {"offer_id": "offer-1", "campaign_id": "campaign-1", "page_key": "solo"}
        first = adapter.submit_action(
            "run-a", "page.build", inputs, request_key="req-key-1", expected_revision=0,
            approval_refs=("approval-9",), target=target,
        )
        self.assertEqual(first["state"], "done")
        self.assertEqual(first["run_id"], "run-a")
        self.assertEqual(first["request_key"], "req-key-1")
        self.assertEqual(first["action"], "page.build")
        self.assertEqual(first["origin"], {"door": "claude-nine"})
        self.assertEqual(first["evidence"], f"runs/run-a/evidence/{first['command_id']}.json")
        self.assertTrue(first["observed_state"].startswith("revision 1 page.build"))
        self.assertEqual(first["expiry"], standin_engine.DEFAULT_EXPIRY)
        self.assertEqual(first["next_supported_action"], "status")
        self.assertFalse(first["local_fallback"])
        self.assertEqual(first["writer"], "paired-service-only")
        wire = json.loads(post_requests(engine)[0].body)
        self.assertEqual(wire["request_key"], "req-key-1")
        self.assertEqual(wire["expected_revision"], 0)
        self.assertEqual(wire["principal"], {"kind": "agent", "id": "operator-a"})
        self.assertEqual(wire["approval_refs"], ["approval-9"])
        self.assertEqual(wire["target"], target)
        self.assertEqual(wire["inputs"], inputs)
        self.assertEqual(wire["binding_id"], "binding-a")
        self.assertEqual(wire["source_channel"], "command_line")
        self.assertEqual(wire["origin"], {"door": "claude-nine"})
        self.assertEqual(wire["command_id"], first["command_id"])
        repeated = adapter.submit_action(
            "run-a", "page.build", inputs, request_key="req-key-1", expected_revision=0,
            approval_refs=("approval-9",), target=target,
        )
        self.assertEqual(repeated["state"], "done")
        self.assertEqual(repeated["command_id"], first["command_id"])
        self.assertEqual(repeated["evidence"], first["evidence"])
        self.assertEqual(engine.command_executions, ["req-key-1"])
        changed = adapter.submit_action(
            "run-a", "page.build", {"page_key": "changed"}, request_key="req-key-1",
            expected_revision=1, approval_refs=("approval-9",), target=target,
        )
        self.assertEqual(changed["state"], "refused")
        self.assertEqual(changed["failure_code"], "conflict")
        self.assertEqual(changed["retry"], "after_fresh_diff")
        self.assertEqual(engine.command_executions, ["req-key-1"])
        stale = adapter.submit_action(
            "run-a", "page.check", {"page_key": "solo"}, request_key="req-key-2", expected_revision=0,
        )
        self.assertEqual(stale["state"], "refused")
        self.assertEqual(stale["failure_code"], "stale_revision")
        self.assertEqual(stale["retry"], "after_fresh_diff")
        self.assertEqual(engine.command_executions, ["req-key-1"])
        retried = adapter.submit_action(
            "run-a", "page.check", {"page_key": "solo"}, request_key="req-key-2", expected_revision=1,
        )
        self.assertEqual(retried["state"], "done")
        self.assertEqual(engine.command_executions, ["req-key-1", "req-key-2"])
        chat = adapter.submit_action(
            "run-a", "campaign.set_mode", {"working_mode": "drive_it_myself"},
            request_key="req-key-3", expected_revision=2, source_channel="chat",
        )
        self.assertEqual(chat["state"], "done")
        self.assertEqual(json.loads(post_requests(engine)[-1].body)["source_channel"], "chat")

    def test_a4_skill_files_registration_docs_and_operator_paths(self):
        files = [
            os.path.join(SKILL_DIR, "SKILL.md"),
            os.path.join(PAIRED_DIR, "paired_adapter.py"),
            os.path.join(PAIRED_DIR, "command_schema.json"),
            os.path.join(PAIRED_DIR, "registration.json"),
            os.path.join(HERE, "standin_engine.py"),
            os.path.join(HERE, "test_f56_paired_adapter.py"),
        ]
        for path in files:
            self.assertTrue(os.path.isfile(path), path)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn("/" + "Users/", text)
            self.assertNotIn("/" + "Volumes/", text)
        with open(os.path.join(PAIRED_DIR, "registration.json"), encoding="utf-8") as handle:
            registration = json.load(handle)
        self.assertEqual(registration["schema"], "blackceo.skill.registration/1")
        self.assertEqual(registration["skill"]["name"], "ultimate-funnel-ai")
        self.assertEqual(registration["skill"]["number"], "86")
        self.assertEqual(registration["skill"]["directory"], ".claude/skills/ultimate-funnel-ai")
        self.assertEqual(registration["skill"]["entry"], "SKILL.md")
        self.assertEqual(registration["skill"]["mode"], "paired")
        self.assertFalse(registration["installation"]["local_campaign_writer"])
        self.assertFalse(registration["installation"]["standalone_writer"])
        self.assertEqual(registration["installation"]["openclaw_paths"], [])
        self.assertEqual(registration["installation"]["service"]["pinned_service_version"], "1.0.0")
        with open(os.path.join(PAIRED_DIR, "command_schema.json"), encoding="utf-8") as handle:
            schema = json.load(handle)
        self.assertEqual(schema["protocol"], "ufa-paired/1")
        self.assertEqual(schema["pinned_service_version"], "1.0.0")
        self.assertEqual(schema["origin_door"], "claude-nine")
        self.assertEqual(set(schema["operations"]), {
            "pair", "capabilities", "status", "reopen", "events", "reports", "submit", "send_event",
        })
        with open(os.path.join(SKILL_DIR, "SKILL.md"), encoding="utf-8") as handle:
            skill_text = handle.read()
        self.assertTrue(skill_text.startswith("---\n"))
        front = skill_text.split("---\n", 2)[1]
        keys = [line.split(":", 1)[0] for line in front.splitlines() if line and not line.startswith(" ") and ":" in line]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertIn("name: ultimate-funnel-ai", front)
        self.assertIn("version: \"1.0.0\"", front)
        self.assertIn("Run from: claude-nine", skill_text)
        for operation in schema["operations"]:
            self.assertIn(operation, skill_text)
        for path in (ADAPTER_PATH, os.path.join(HERE, "standin_engine.py"), os.path.abspath(__file__)):
            with open(path, encoding="utf-8") as handle:
                ast.parse(handle.read())


if __name__ == "__main__":
    unittest.main(verbosity=2)
