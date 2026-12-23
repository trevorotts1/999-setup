"""Shared fixtures and helpers for the N02 tests (standard library only).

Nothing here reads a credential, calls a provider or opens a browser. All names are the
made-up ones the frozen examples use (client-a, location-a, run-a, Example Company).
"""
from __future__ import annotations

import importlib.util
import os
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILL_PARENT = ROOT / ".claude" / "skills" / "ultimate-funnel-ai"
SKILL6_TOOLS = ROOT / ".claude" / "skills" / "ghl-install-pages" / "tools"
for entry in (str(SKILL_PARENT), str(SKILL6_TOOLS)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from owner import approvals, local, shapes, show  # noqa: E402

# A claude-nine session sets these in every shell it opens. They are cleared here, so the suite answers
# the same inside and outside a session; the test that is about them sets them itself.
SESSION_VARS = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")
for name in SESSION_VARS:
    os.environ.pop(name, None)

CLIENT = "client-a"
LOCATION = "location-a"
WORKSPACE = "workspace-a"
RUN = "run-a"
T0 = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
EXPIRES = "2030-01-01T00:00:00Z"
OWNER_ID = "local-owner"


def at(moment):
    """A `now` function for the module under test."""
    return lambda: moment


def iso(moment):
    return local.time_text(moment)


def request(**over):
    req = {
        "kind": "publish",
        "action": "page.publish",
        "object": {"kind": "page", "id": "run-a:solo:A", "revision": 1},
        "plan": "Publish the page for solo owners.",
        "audience": "Solo owners who clicked the ad",
        "amount": None,
        "expires_at": EXPIRES,
        "undo": "The page goes back to a draft.",
    }
    req.update(over)
    return req


def owner(tmp_path, *, now=T0, terminal=None, data_dir=None, owner_id=OWNER_ID):
    folder = data_dir if data_dir is not None else (Path(tmp_path) / "data")
    return approvals.OwnerApprovals(folder, now=at(now), owner_id=owner_id, terminal=terminal)


def command(approval_id, **over):
    cmd = {
        "schema_version": "1.0", "client_id": CLIENT, "workspace_id": WORKSPACE,
        "location_id": LOCATION, "run_id": RUN, "command_id": "command-1",
        "request_key": "request-1", "source_channel": "chat",
        "principal": {"kind": "owner", "id": "owner-1"}, "binding_id": "binding-a",
        "action": "page.publish", "target": {"kind": "page", "id": "run-a:solo:A"},
        "expected_revision": 1, "inputs": {}, "approval_refs": [approval_id],
    }
    cmd.update(over)
    return cmd


class FakeTerminal:
    """A stand-in for the person's own terminal inside a test."""

    def __init__(self, answer="yes\n", is_tty=True):
        self._answer = answer
        self.is_tty = is_tty
        self.questions = []

    def answer(self, question):
        self.questions.append(question)
        return self._answer


class NoTerminal:
    """No terminal at all, as a tool call from the model."""

    is_tty = False

    def answer(self, question):
        raise AssertionError("a question must never be put to a terminal that is not there")


def files_under(folder):
    folder = Path(folder)
    if not folder.exists():
        return []
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())


def f03_rule_check(approvals_obj, cmd, kind, object_ref, *, amount=None, now_text=None):
    """F03's own Authority.check rules applied over the frozen Approvals.read, for the standalone test.

    Mirrors ufa/core/authority/authority.py: the approval must be a decided owner yes for this
    client, location, run, kind, action (or the action it is a step of), exact object and
    revision, unexpired, and covering the amount.
    """
    if not isinstance(cmd, dict):
        raise shapes.NotAuthorized("no command was given")
    shapes.names_client(cmd.get("client_id"))
    at_text = now_text or iso(T0)
    if kind not in shapes.APPROVAL_KINDS:
        raise shapes.NotAuthorized("not an approval kind")
    if shapes.check_object_ref(object_ref, "object"):
        raise shapes.NotAuthorized("bad object")
    if amount is not None and shapes.check_money(amount, "amount"):
        raise shapes.NotAuthorized("bad amount")
    refs = cmd.get("approval_refs")
    if not isinstance(refs, list) or not refs:
        raise shapes.NotAuthorized("the command names no owner approval")
    reasons = []
    for approval_id in refs:
        approval = approvals_obj.read(cmd["client_id"], approval_id)
        if approval is None:
            reasons.append("no such approval")
            continue
        req = approval["request"]
        why = []
        if approval["approval_id"] != approval_id:
            why.append("read under another id")
        if approval["client_id"] != cmd["client_id"]:
            why.append("another client")
        if approval["status"] != "approved":
            why.append(f"the approval is {approval['status']}")
        decider = approval["decided_by"]
        if not isinstance(decider, dict) or decider.get("kind") != "owner" or not decider.get("id"):
            why.append("not decided by the owner")
        if (approval["location_id"], approval["run_id"]) != (cmd.get("location_id"), cmd.get("run_id")):
            why.append("another location or campaign")
        if req["kind"] != kind:
            why.append("another kind")
        if req["action"] not in shapes.approved_as(cmd["action"]):
            why.append("another action")
        if req["object"] != object_ref:
            why.append("another version or another thing")
        if req["expires_at"] <= at_text:
            why.append("it has run out")
        limit = req["amount"]
        if (amount is None) != (limit is None) or (
                amount is not None and (amount["currency"] != limit["currency"]
                                        or amount["amount_minor"] > limit["amount_minor"])):
            why.append("it does not cover this amount")
        if not why:
            return approval
        reasons.append(f"{approval_id}: " + "; ".join(why))
    raise shapes.NotAuthorized("; ".join(reasons))


def load_skill6_publish_gate():
    """Skill 6's own publish gate, read unchanged from this repository."""
    path = SKILL6_TOOLS / "ghl_publish_approval.py"
    spec = importlib.util.spec_from_file_location("ghl_publish_approval", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---- stored-record fixtures (shaped like the frozen examples.json) -----------------------------
def campaign_record(**over):
    record = {
        "schema_version": "1.0", "client_id": CLIENT, "workspace_id": WORKSPACE, "location_id": LOCATION,
        "run_id": RUN, "revision": 1, "offer_revision": 1, "build_state": "draft",
        "provider_delivery_state": "absent", "experiment_state": "none",
        "working_mode": "do_it_for_me", "offer_name": "Evening class", "goal": "Registrations",
    }
    record.update(over)
    return record


def destination_record(**over):
    record = {
        "schema_version": "1.0", "client_id": CLIENT, "workspace_id": WORKSPACE, "location_id": LOCATION,
        "run_id": RUN, "destination_id": "destination-1", "revision": 1, "promise_id": "promise-1",
        "target": {"kind": "page", "ref": "page-0"}, "link_version": 1, "source_precision": "ad_set",
        "approved_default": {"target": {"kind": "page", "ref": "page-0"}, "approval_id": None},
        "approved_tags": ["solo", "creators"], "default_page_key": "main",
        "pages": [
            {"page_key": "main", "address": "https://www.example.com/class", "rules": {},
             "state": "published", "versions": [{"version": "A", "revision": 1, "page_id": "page-0"}]},
            {"page_key": "solo", "address": "https://www.example.com/solo",
             "rules": {"audience_tag": "solo"}, "state": "published",
             "versions": [{"version": "A", "revision": 1, "page_id": "page-1"},
                          {"version": "B", "revision": 1, "page_id": "page-2"}]},
            {"page_key": "creators", "address": None, "rules": {"audience_tag": "creators"},
             "state": "draft", "versions": [{"version": "A", "revision": 1, "page_id": None}]},
        ],
    }
    record.update(over)
    return record


def experiment_record(experiment_id="experiment-1", page_key="solo", **over):
    record = {
        "schema_version": "1.0", "client_id": CLIENT, "workspace_id": WORKSPACE, "location_id": LOCATION,
        "run_id": RUN, "experiment_id": experiment_id, "revision": 1, "state": "awaiting_decision",
        "route": {"destination_id": "destination-1", "page_key": page_key},
        "page_kind": "opt_in", "visitor_temperature": "cold", "owner": "owner-1",
        "hypothesis": "Speaking to time brings more sign-ups than speaking to money.",
        "unit": "visitor", "eligible": "Everyone who opens the page.",
        "baseline_rate": 0.1, "spend_limit": None,
        "undo": "Version A stays stored and goes back in.",
        "baseline": {"version": "A", "revision": 1}, "challenger": {"version": "B", "revision": 1},
        "version_b": {
            "idea": "B0", "reason": "The second angle speaks to time, not money.",
            "number_to_move": "registration", "unchanged": ["the look", "the form", "every picture"],
            "file": "runs/run-a/solo/version-b.json",
            "sha256": "0000000000000000000000000000000000000000000000000000000000000000"},
        "stopping_rule": {"min_days": 14, "max_enrollment_days": 42, "target_total": 1400},
        "outcome": {"metric": "registration", "window_days": 7, "min_gain_points": 5},
        "quality": {"metric": "attendance", "window_days": 7, "max_loss_points": 5, "min_mature_per_arm": 50},
        "decision": None, "frozen_evidence": None, "authority": "ask_owner",
        "old_route": "page-1", "new_route": None, "recovery_status": "ready",
    }
    record.update(over)
    return record


def decision_record(experiment_id="experiment-1", **over):
    record = {
        "schema_version": "1.0", "client_id": CLIENT, "workspace_id": WORKSPACE, "location_id": LOCATION,
        "run_id": RUN, "decision_id": "decision-1", "experiment_id": experiment_id,
        "page_key": "solo", "idea": "B0", "page_kind": "opt_in", "visitor_temperature": "cold",
        "metric": "registration", "verdict": "recommend_b",
        "number_verdict": {
            "a": {"visitors": 700, "outcomes": 70, "rate": 0.1},
            "b": {"visitors": 700, "outcomes": 112, "rate": 0.16},
            "difference_points": 6.0, "z": 3.34, "interval_points": [2.5, 9.5],
            "winner": "B", "quality_ok": True},
        "reason": "B brought 42 more sign-ups from the same number of visitors.",
        "cutoff": "2026-12-22T14:30:00Z", "decided_at": "2026-12-22T14:30:00Z",
        "evidence": "runs/run-a/tests/experiment-1.json",
    }
    record.update(over)
    return record


def step_event(event_id, step, *, stage=None, stage_state=None, occurred_at="2026-12-22T14:30:00Z",
               line="Working on the page.", state="now", **over):
    event = {
        "schema_version": "1.0", "client_id": CLIENT, "workspace_id": WORKSPACE, "location_id": LOCATION,
        "run_id": RUN, "event_id": event_id, "occurred_at": occurred_at, "event_type": "step",
        "step": step, "state": state, "line": line,
    }
    if stage is not None:
        event["stage"] = stage
    if stage_state is not None:
        event["stage_state"] = stage_state
    event.update(over)
    return event


def card_event(event_id, title, *, record, state="waiting_on_owner", occurred_at="2026-12-22T14:31:00Z",
               **over):
    event = {
        "schema_version": "1.0", "client_id": CLIENT, "workspace_id": WORKSPACE, "location_id": LOCATION,
        "run_id": RUN, "event_id": event_id, "occurred_at": occurred_at, "event_type": "card",
        "card_kind": "page", "record": record, "title": title, "state": state,
        "pictures": [], "content": {"lines": ["Ready for you to look at"]}, "next_actions": [],
    }
    event.update(over)
    return event


def named_event(event_id, event_type, body, *, occurred_at="2026-12-22T15:00:00Z", **over):
    event = {
        "schema_version": "1.0", "client_id": CLIENT, "workspace_id": WORKSPACE, "location_id": LOCATION,
        "run_id": RUN, "event_id": event_id, "occurred_at": occurred_at, "event_type": event_type,
        "body": body,
    }
    event.update(over)
    return event


def page_revision_record(page_key, version, *, revision=1, html_file=None, record_id=None):
    body = {
        "page_key": page_key, "version": version, "page_kind": "opt_in",
        "visitor_temperature": "cold", "promise_id": "promise-1",
        "html_file": html_file or f"runs/run-a/{page_key}/r{revision}.html",
        "paste_ready_file": f"runs/run-a/{page_key}/r{revision}-paste.html",
        "pictures": [{"view": "phone", "file": f"runs/run-a/{page_key}/r{revision}-390.png"}],
        "copy_revision": 1, "creative_ids": ["creative-1"], "form_id": None, "scripts": [],
        "destination_id": "destination-1", "design_system": 2, "design_record": None,
        "look_receipt": None, "version_b": None, "undo_point": None, "needs_look": False,
    }
    return {
        "schema_version": "1.0", "client_id": CLIENT, "workspace_id": WORKSPACE, "location_id": LOCATION,
        "run_id": RUN, "kind": "page_revision", "record_id": record_id or f"{RUN}:{page_key}:{version}",
        "revision": revision, "body": body,
    }


def test_numbers_record(experiment_id, numbers, source, read_at, *, record_id=None, revision=1):
    return {
        "schema_version": "1.0", "client_id": CLIENT, "workspace_id": WORKSPACE, "location_id": LOCATION,
        "run_id": RUN, "kind": "test_numbers",
        "record_id": record_id or f"test-numbers:{experiment_id}", "revision": revision,
        "body": {"experiment_id": experiment_id, "numbers": numbers, "source": source, "read_at": read_at},
    }


def stored_record(kind, record_id, body, *, revision=1, **over):
    record = {
        "schema_version": "1.0", "client_id": CLIENT, "workspace_id": WORKSPACE, "location_id": LOCATION,
        "run_id": RUN, "kind": kind, "record_id": record_id, "revision": revision, "body": body,
    }
    record.update(over)
    return record


# ---- audit hook: prove nothing opens an OpenClaw or Command Center folder -----------------------
_OPENED = []
_RECORDING = [False]


def _audit(event, args):
    if _RECORDING[0] and event == "open":
        try:
            _OPENED.append(str(args[0]))
        except Exception:
            pass


sys.addaudithook(_audit)


@contextmanager
def record_opened_paths():
    _OPENED.clear()
    _RECORDING[0] = True
    try:
        yield _OPENED
    finally:
        _RECORDING[0] = False


# ---- page file checks ---------------------------------------------------------------------------
class _Tags(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.attrs = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        for name, value in attrs:
            self.attrs.append((tag, name, value))

    handle_startendtag = handle_starttag


def page_tags(page_html):
    parser = _Tags()
    parser.feed(page_html)
    parser.close()
    return parser.tags, parser.attrs
