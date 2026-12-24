"""N02 rows A1, A2 and A3: the person's own yes, for claude-nine by itself."""
from __future__ import annotations

import json
import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from support import (
    CLIENT, EXPIRES, LOCATION, OWNER_ID, RUN, ROOT, SESSION_VARS, T0, FakeTerminal, NoTerminal, at,
    command, files_under, f03_rule_check, iso, load_skill6_publish_gate, owner, request,
)
from owner import approvals, shapes

CLI = ROOT / ".claude" / "skills" / "ultimate-funnel-ai" / "owner" / "cli.py"


def snapshot(folder):
    folder = Path(folder)
    if not folder.exists():
        return {}
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def run_cli(*argv, input_text=None):
    return subprocess.run([sys.executable, str(CLI), *argv], input=input_text, text=True,
                          capture_output=True, timeout=30)


def run_in_pty(argv, typed=b"yes\n", timeout=15):
    """Run the CLI with a real pseudo-terminal as its stdin, stdout and stderr."""
    master, slave = pty.openpty()
    proc = subprocess.Popen([sys.executable, str(CLI), *argv], stdin=slave, stdout=slave, stderr=slave,
                            close_fds=True, env=dict(os.environ))
    os.close(slave)
    out = b""
    try:
        os.write(master, typed)
        deadline = time.time() + timeout
        while time.time() < deadline:
            ready, _, _ = select.select([master], [], [], 0.2)
            if ready:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                out += chunk
            elif proc.poll() is not None:
                break
        code = proc.wait(timeout=5)
    finally:
        os.close(master)
        if proc.poll() is None:
            proc.kill()
    return code, out.decode("utf-8", "replace")


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.data = self.tmp / "data"

    def tearDown(self):
        self._tmp.cleanup()

    def ask(self, own=None, **over):
        own = own or owner(self.tmp)
        return own.ask(CLIENT, LOCATION, RUN, request(**over))

    def approved(self, **over):
        own = owner(self.tmp, terminal=FakeTerminal("yes\n"))
        asked = self.ask(own, **over)
        approved = own.decide(asked["approval_id"], asked["fingerprint"])
        return own, approved


class TestA1PendingRequest(Base):
    def test_asking_writes_one_pending_request_naming_action_object_location_amount_and_expiry(self):
        own = owner(self.tmp)
        amount = {"amount_minor": 5000, "currency": "USD"}
        asked = own.ask(CLIENT, LOCATION, RUN, request(
            kind="paid_asset_budget", action="picture.make",
            object={"kind": "creative", "id": "creative-1", "revision": 2},
            plan="Make the ad picture for the solo audience.", amount=amount))
        self.assertEqual(asked["status"], "pending")
        self.assertFalse(asked["reused"])
        approval_path = self.data / "approvals" / f"{asked['approval_id']}.json"
        self.assertEqual(files_under(self.data),
                         [f"approvals/{asked['approval_id']}.json",
                          f"approvals/meta/{asked['approval_id']}.json"])
        record = json.loads(approval_path.read_text(encoding="utf-8"))
        shapes.check_approval(record)
        self.assertEqual(set(record), set(shapes.APPROVAL_KEYS))
        self.assertEqual(record["status"], "pending")
        self.assertIsNone(record["decided_by"])
        self.assertIsNone(record["decided_at"])
        self.assertIsNone(record["decided_in"])
        req = record["request"]
        self.assertEqual(req["action"], "picture.make")
        self.assertEqual(req["object"], {"kind": "creative", "id": "creative-1", "revision": 2})
        self.assertEqual(req["amount"], amount)
        self.assertEqual(req["expires_at"], EXPIRES)
        self.assertEqual(record["location_id"], LOCATION)
        self.assertEqual(record["run_id"], RUN)
        self.assertEqual(record["client_id"], CLIENT)
        # The printed message names the exact question and the one line to paste elsewhere.
        message = asked["message"]
        for piece in ("Make the ad picture for the solo audience.", "picture.make", "creative creative-1",
                      "revision 2", LOCATION, RUN, "USD 50.00", EXPIRES, "The page goes back to a draft."):
            self.assertIn(piece, message)
        self.assertIn("Nothing happens until you say yes.", message)
        self.assertIn("separate Terminal window, outside the claude-nine session", message)
        self.assertIn("yes --approval-id " + asked["approval_id"], message)
        self.assertIn("--expect " + asked["fingerprint"], message)

    def test_asking_the_same_question_again_returns_the_one_pending_request(self):
        own = owner(self.tmp)
        first = self.ask(own)
        second = self.ask(own)
        self.assertEqual(first["approval_id"], second["approval_id"])
        self.assertEqual(first["fingerprint"], second["fingerprint"])
        self.assertTrue(second["reused"])
        self.assertEqual(len(list((self.data / "approvals").glob("*.json"))), 1)

    def test_nothing_acts_on_a_pending_request(self):
        own = owner(self.tmp, terminal=FakeTerminal("yes\n"))
        asked = self.ask(own)
        approval_id = asked["approval_id"]
        pending = own.read(CLIENT, approval_id)
        self.assertEqual(pending["status"], "pending")
        with self.assertRaises(shapes.NotAuthorized):
            own.check(command(approval_id), "publish", request()["object"])
        with self.assertRaises(shapes.NotAuthorized):
            own.consume(CLIENT, approval_id)
        with self.assertRaises(shapes.NotAuthorized):
            own.copy_for_publish_gate(CLIENT, RUN, approval_id, ["page-1"])
        with self.assertRaises(shapes.NotAuthorized):
            f03_rule_check(own, command(approval_id), "publish", request()["object"], now_text=iso(T0))
        self.assertFalse((self.data / "publish-approvals").exists())
        self.assertFalse((self.data / "approvals" / "used").exists())
        self.assertFalse((self.data / "approvals" / "decide").exists())

    def test_bad_requests_are_refused_and_write_nothing(self):
        own = owner(self.tmp)
        cases = [
            (request(kind="not_a_kind"), "kind"),
            (request(expires_at="2026-12-23T11:59:59Z"), "expires_at"),
            (request(expires_at="2026-02-31T00:00:00Z"), "expires_at"),
            (request(amount={"amount_minor": -1, "currency": "USD"}), "amount_minor"),
            (request(amount={"amount_minor": 5, "currency": "usd"}), "currency"),
            (request(plan="two\nlines"), "plan"),
            (request(extra="no"), "may not have"),
            (request(plan="use key sk-ABCDEFGHIJKLMNOPQRSTUVWXYZ123456 now"), "secret"),
        ]
        for req, word in cases:
            with self.subTest(word=word, req=req):
                with self.assertRaises(shapes.Refusal) as caught:
                    own.ask(CLIENT, LOCATION, RUN, req)
                self.assertIn(word, str(caught.exception))
        self.assertEqual(files_under(self.data), [])
        with self.assertRaises(shapes.NoClient):
            own.ask("", LOCATION, RUN, request())
        self.assertEqual(files_under(self.data), [])


class TestA2PersonsOwnTerminal(Base):
    def test_with_no_terminal_the_yes_refuses_and_writes_nothing(self):
        for terminal in (NoTerminal(), FakeTerminal("yes\n", is_tty=False)):
            with self.subTest(terminal=type(terminal).__name__):
                own = owner(self.tmp, terminal=terminal)
                asked = self.ask(own)
                before = snapshot(self.data)
                with self.assertRaises(shapes.Refusal) as caught:
                    own.decide(asked["approval_id"], asked["fingerprint"])
                self.assertIn("terminal", str(caught.exception))
                self.assertEqual(snapshot(self.data), before)
                self.assertEqual(own.read(CLIENT, asked["approval_id"])["status"], "pending")

    def test_a_yes_from_the_persons_own_terminal_is_bound_to_the_exact_question(self):
        terminal = FakeTerminal("yes\n", is_tty=True)
        own = owner(self.tmp, terminal=terminal)
        amount = {"amount_minor": 5000, "currency": "USD"}
        asked = self.ask(own, kind="paid_asset_budget", action="picture.make",
                         object={"kind": "creative", "id": "creative-1", "revision": 2}, amount=amount,
                         plan="Make the ad picture for the solo audience.")
        approved = own.decide(asked["approval_id"], asked["fingerprint"])
        self.assertEqual(approved["status"], "approved")
        self.assertEqual(approved["decided_by"], {"kind": "owner", "id": OWNER_ID})
        self.assertEqual(approved["decided_at"], iso(T0))
        self.assertEqual(approved["decided_in"], "terminal")
        self.assertEqual(approved["request"]["amount"], amount)
        self.assertEqual(own.read(CLIENT, asked["approval_id"])["status"], "approved")
        question = terminal.questions[-1]
        for piece in ("Make the ad picture", "picture.make", "creative-1", "USD 50.00", LOCATION,
                      EXPIRES, "The page goes back to a draft.", "Type yes to approve"):
            self.assertIn(piece, question)

    def test_an_approved_file_with_no_decide_marker_is_not_a_yes(self):
        amount = {"amount_minor": 50000, "currency": "USD"}
        launch = {"kind": "campaign", "id": RUN}
        own = owner(self.tmp)
        approval_id = self.ask(own, kind="paid_launch", action="ads.launch", object=launch,
                               amount=amount)["approval_id"]
        path = self.data / "approvals" / f"{approval_id}.json"
        forged = json.loads(path.read_text(encoding="utf-8"))
        forged.update(status="approved", decided_by={"kind": "owner", "id": OWNER_ID},
                      decided_at=iso(T0), decided_in="terminal")
        path.write_text(json.dumps(forged), encoding="utf-8")
        decide = self.data / "approvals" / "decide"
        # No marker at all, then markers that do not record this yes.
        for marker in (None, "not json", "[]", json.dumps({"decided_at": iso(T0 - timedelta(seconds=1))})):
            with self.subTest(marker=marker):
                if marker is not None:
                    decide.mkdir(exist_ok=True)
                    (decide / approval_id).write_text(marker, encoding="utf-8")
                view = own.read(CLIENT, approval_id)
                self.assertEqual(view["status"], "pending")
                self.assertEqual((view["decided_by"], view["decided_at"], view["decided_in"]), (None, None, None))
                with self.assertRaises(shapes.NotAuthorized) as caught:
                    own.check(command(approval_id, action="ads.launch"), "paid_launch", launch, amount=amount)
                self.assertIn("the approval is pending", str(caught.exception))

    def test_the_yes_command_refuses_inside_a_claude_session(self):
        for name in SESSION_VARS:
            with self.subTest(variable=name), mock.patch.dict(os.environ, {name: "1"}):
                terminal = FakeTerminal("yes\n", is_tty=True)
                own = owner(self.tmp, terminal=terminal)
                asked = self.ask(own)
                before = snapshot(self.data)
                with self.assertRaises(shapes.Refusal) as caught:
                    own.decide(asked["approval_id"], asked["fingerprint"])
                self.assertIn("Paste the line into a separate Terminal window", str(caught.exception))
                self.assertEqual(terminal.questions, [])
                self.assertFalse((self.data / "approvals" / "decide" / asked["approval_id"]).exists())
                self.assertEqual(snapshot(self.data), before)

    def test_anything_other_than_yes_refuses_and_writes_nothing(self):
        for answer in ("no\n", "y\n", "", "yes please\n"):
            with self.subTest(answer=answer):
                own = owner(self.tmp, terminal=FakeTerminal(answer))
                asked = self.ask(own)
                before = snapshot(self.data)
                with self.assertRaises(shapes.Refusal):
                    own.decide(asked["approval_id"], asked["fingerprint"])
                self.assertEqual(snapshot(self.data), before)
                self.assertEqual(own.read(CLIENT, asked["approval_id"])["status"], "pending")

    def test_when_the_action_has_changed_since_it_was_asked_the_yes_refuses_and_writes_nothing(self):
        own = owner(self.tmp, terminal=FakeTerminal("yes\n"))
        asked = self.ask(own)
        approval_id = asked["approval_id"]
        path = self.data / "approvals" / f"{approval_id}.json"
        changed = json.loads(path.read_text(encoding="utf-8"))
        changed["request"]["object"]["revision"] = 9
        changed["request"]["plan"] = "Publish the page and email the whole list."
        path.write_text(json.dumps(changed, sort_keys=True, indent=1) + "\n", encoding="utf-8")
        before = snapshot(self.data)
        with self.assertRaises(shapes.Refusal) as caught:
            own.decide(approval_id, asked["fingerprint"])
        self.assertIn("changed since it was asked", str(caught.exception))
        self.assertEqual(snapshot(self.data), before)
        with self.assertRaises(shapes.Refusal) as reading:
            own.read(CLIENT, approval_id)
        self.assertIn("changed since it was asked", str(reading.exception))

    def test_a_line_for_one_request_cannot_decide_another(self):
        own = owner(self.tmp, terminal=FakeTerminal("yes\n"))
        first = self.ask(own)
        second = self.ask(own, plan="Publish a different page.", object={"kind": "page", "id": "run-a:solo:B",
                                                                          "revision": 1})
        before = snapshot(self.data)
        with self.assertRaises(shapes.Refusal):
            own.decide(second["approval_id"], first["fingerprint"])
        self.assertEqual(snapshot(self.data), before)

    def test_cli_without_a_terminal_refuses_even_when_yes_is_piped_in(self):
        own = owner(self.tmp)
        asked = self.ask(own)
        before = snapshot(self.data)
        result = run_cli("yes", "--approval-id", asked["approval_id"], "--expect", asked["fingerprint"],
                         "--data-dir", str(self.data), input_text="yes\n")
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("terminal", result.stderr.lower())
        self.assertEqual(snapshot(self.data), before)
        self.assertEqual(own.read(CLIENT, asked["approval_id"])["status"], "pending")

    def test_cli_in_a_real_pseudo_terminal_accepts_the_persons_yes(self):
        own = owner(self.tmp)
        asked = self.ask(own)
        code, output = run_in_pty(["yes", "--approval-id", asked["approval_id"],
                                   "--expect", asked["fingerprint"], "--data-dir", str(self.data)])
        self.assertEqual(code, 0, output)
        self.assertIn("Approved", output)
        self.assertIn("Type yes to approve", output)
        approved = own.read(CLIENT, asked["approval_id"])
        self.assertEqual(approved["status"], "approved")
        self.assertEqual(approved["decided_by"], {"kind": "owner", "id": OWNER_ID})
        self.assertEqual(approved["decided_in"], "terminal")


class TestA3UsedOnceExpiresRevokedAndCopied(Base):
    def setUp(self):
        super().setUp()
        self.six = load_skill6_publish_gate()

    def test_a_grant_checked_again_at_the_moment_of_action_follows_f03_rules(self):
        own, approved = self.approved()
        approval_id = approved["approval_id"]
        obj = {"kind": "page", "id": "run-a:solo:A", "revision": 1}
        grant = own.check(command(approval_id), "publish", obj)
        shapes.check_grant(grant)
        self.assertEqual(set(grant), set(shapes.GRANT_KEYS))
        self.assertEqual(grant["grant_id"], "grant:" + approval_id)
        self.assertEqual(grant["approval_id"], approval_id)
        self.assertEqual(grant["actor"], OWNER_ID)
        self.assertEqual(grant["object"], obj)
        self.assertEqual(grant["expires_at"], EXPIRES)
        self.assertEqual(grant["recovery"], "The page goes back to a draft.")
        self.assertEqual(f03_rule_check(own, command(approval_id), "publish", obj)["approval_id"], approval_id)
        bad = [
            (command(approval_id), "publish", {"kind": "page", "id": "run-a:solo:A", "revision": 2}, None),
            (command(approval_id, action="page.change_text"), "publish", obj, None),
            (command(approval_id), "automation_write", obj, None),
            (command(approval_id, location_id="location-b"), "publish", obj, None),
            (command(approval_id, run_id="run-b"), "publish", obj, None),
            (command(approval_id), "publish", obj, {"amount_minor": 1, "currency": "USD"}),
            (command(approval_id, approval_refs=[]), "publish", obj, None),
        ]
        for cmd, kind, object_ref, amount in bad:
            with self.subTest(kind=kind, action=cmd.get("action"), amount=amount):
                with self.assertRaises(shapes.NotAuthorized):
                    own.check(cmd, kind, object_ref, amount=amount)
        with self.assertRaises(shapes.NoClient):
            own.check(command(approval_id, client_id=""), "publish", obj)
        other = owner(self.tmp / "other", now=T0 + timedelta(0))
        self.assertIsNone(other.read(CLIENT, approval_id))

    def test_an_amount_yes_covers_that_amount_and_no_more(self):
        own, approved = self.approved(kind="paid_asset_budget", action="picture.make",
                                      object={"kind": "creative", "id": "creative-1"},
                                      amount={"amount_minor": 5000, "currency": "USD"})
        aid = approved["approval_id"]
        cmd = command(aid, action="picture.make")
        obj = {"kind": "creative", "id": "creative-1"}
        grant = own.check(cmd, "paid_asset_budget", obj, amount={"amount_minor": 5000, "currency": "USD"})
        self.assertEqual(grant["amount"], {"amount_minor": 5000, "currency": "USD"})
        own.check(cmd, "paid_asset_budget", obj, amount={"amount_minor": 4000, "currency": "USD"})
        for worse in ({"amount_minor": 5001, "currency": "USD"}, {"amount_minor": 100, "currency": "EUR"}, None):
            with self.assertRaises(shapes.NotAuthorized):
                own.check(cmd, "paid_asset_budget", obj, amount=worse)

    def test_a_larger_actions_yes_covers_the_small_step_it_is_made_of(self):
        own, approved = self.approved(action="page.restore")
        grant = own.check(command(approved["approval_id"], action="page.publish"), "publish",
                          {"kind": "page", "id": "run-a:solo:A", "revision": 1})
        self.assertEqual(grant["action"], "page.publish")

    def test_a_yes_is_used_once(self):
        own, approved = self.approved()
        approval_id = approved["approval_id"]
        cmd = command(approval_id)
        obj = {"kind": "page", "id": "run-a:solo:A", "revision": 1}
        gate = own.copy_for_publish_gate(CLIENT, RUN, approval_id, ["page-1"])
        self.assertEqual(self.six.record_refusals(
            self.six.read_record(gate["approval_ref"], gate["store_folder"]), gate["approval_ref"],
            location_id=LOCATION, page_id="page-1", now=T0.timestamp()), [])
        first = own.consume(CLIENT, approval_id, command=cmd)
        self.assertEqual(first["status"], "used")
        self.assertEqual(own.read(CLIENT, approval_id)["status"], "superseded")
        with self.assertRaises(shapes.NotAuthorized) as caught:
            own.consume(CLIENT, approval_id, command=cmd)
        self.assertIn("already used", str(caught.exception))
        with self.assertRaises(shapes.NotAuthorized):
            own.check(cmd, "publish", obj)
        with self.assertRaises(shapes.NotAuthorized):
            f03_rule_check(own, cmd, "publish", obj, now_text=iso(T0))
        used_copy = self.six.read_record(gate["approval_ref"], gate["store_folder"])
        self.assertEqual(used_copy["used_at"], iso(T0))
        self.assertTrue(used_copy["revoked"])
        self.assertTrue(any("revoked" in why for why in self.six.record_refusals(
            used_copy, gate["approval_ref"], location_id=LOCATION, page_id="page-1", now=T0.timestamp())))

    def test_a_yes_expires(self):
        own = owner(self.tmp, terminal=FakeTerminal("yes\n"))
        asked = self.ask(own, expires_at=iso(T0 + timedelta(minutes=30)))
        approved = own.decide(asked["approval_id"], asked["fingerprint"])
        self.assertEqual(approved["status"], "approved")
        later = owner(self.tmp, now=T0 + timedelta(hours=1), terminal=FakeTerminal("yes\n"))
        self.assertEqual(later.read(CLIENT, approved["approval_id"])["status"], "expired")
        cmd = command(approved["approval_id"])
        with self.assertRaises(shapes.NotAuthorized):
            later.check(cmd, "publish", {"kind": "page", "id": "run-a:solo:A", "revision": 1})
        with self.assertRaises(shapes.NotAuthorized):
            later.consume(CLIENT, approved["approval_id"])
        with self.assertRaises(shapes.NotAuthorized):
            later.copy_for_publish_gate(CLIENT, RUN, approved["approval_id"], ["page-1"])
        with self.assertRaises(shapes.NotAuthorized):
            f03_rule_check(later, cmd, "publish", {"kind": "page", "id": "run-a:solo:A", "revision": 1},
                           now_text=iso(T0 + timedelta(hours=1)))
        # A pending request expires too and cannot be approved after its end time.
        pending = self.ask(own, plan="Another question.", expires_at=iso(T0 + timedelta(minutes=30)))
        self.assertEqual(later.read(CLIENT, pending["approval_id"])["status"], "expired")
        before = snapshot(self.data)
        with self.assertRaises(shapes.Refusal):
            later.decide(pending["approval_id"], pending["fingerprint"])
        self.assertEqual(snapshot(self.data), before)

    def test_a_yes_can_be_taken_back_and_the_copied_record_stops_authorizing(self):
        own, approved = self.approved()
        approval_id = approved["approval_id"]
        gate = own.copy_for_publish_gate(CLIENT, RUN, approval_id, ["page-1"])
        record = self.six.read_record(gate["approval_ref"], gate["store_folder"])
        self.assertEqual(self.six.record_refusals(record, gate["approval_ref"], location_id=LOCATION,
                                                  page_id="page-1", now=T0.timestamp()), [])
        revoked = own.revoke(approval_id, reason="owner changed their mind")
        self.assertEqual(revoked["status"], "revoked")
        self.assertEqual(own.read(CLIENT, approval_id)["status"], "revoked")
        cmd = command(approval_id)
        obj = {"kind": "page", "id": "run-a:solo:A", "revision": 1}
        with self.assertRaises(shapes.NotAuthorized):
            own.check(cmd, "publish", obj)
        with self.assertRaises(shapes.NotAuthorized):
            own.consume(CLIENT, approval_id)
        with self.assertRaises(shapes.NotAuthorized):
            own.copy_for_publish_gate(CLIENT, RUN, approval_id, ["page-1"])
        with self.assertRaises(shapes.NotAuthorized):
            f03_rule_check(own, cmd, "publish", obj, now_text=iso(T0))
        copied = self.six.read_record(gate["approval_ref"], gate["store_folder"])
        self.assertTrue(copied["revoked"])
        self.assertTrue(any("revoked" in why for why in self.six.record_refusals(
            copied, gate["approval_ref"], location_id=LOCATION, page_id="page-1", now=T0.timestamp())))

    def test_a_pending_request_can_be_taken_back(self):
        own = owner(self.tmp, terminal=FakeTerminal("yes\n"))
        asked = self.ask(own)
        revoked = own.revoke(asked["approval_id"])
        self.assertEqual(revoked["status"], "revoked")
        before = snapshot(self.data)
        with self.assertRaises(shapes.Refusal):
            own.decide(asked["approval_id"], asked["fingerprint"])
        self.assertEqual(snapshot(self.data), before)

    def test_copy_for_publish_gate_only_ever_copies_a_decided_publish_yes(self):
        own = owner(self.tmp, terminal=FakeTerminal("yes\n"))
        # Pending: refused, nothing written.
        pending = self.ask(own)
        with self.assertRaises(shapes.NotAuthorized):
            own.copy_for_publish_gate(CLIENT, RUN, pending["approval_id"], ["page-1"])
        self.assertFalse((self.data / "publish-approvals").exists())
        # Approved, but another kind: refused.
        own_kind, other_kind = self.approved(kind="automation_write", action="records.write",
                                             object={"kind": "workflow", "id": "workflow-1"})
        with self.assertRaises(shapes.NotAuthorized):
            own_kind.copy_for_publish_gate(CLIENT, RUN, other_kind["approval_id"], ["page-1"])
        self.assertFalse((self.data / "publish-approvals").exists())
        # Approved publish, but for a workflow rather than a page: refused.
        own_flow, flow = self.approved(action="follow_up.turn_on", object={"kind": "workflow", "id": "workflow-1"})
        with self.assertRaises(shapes.NotAuthorized):
            own_flow.copy_for_publish_gate(CLIENT, RUN, flow["approval_id"], ["page-1"])
        # Approved publish on a page: copied into Skill 6's store format.
        own_page, approved = self.approved()
        with self.assertRaises(shapes.NotAuthorized):
            own_page.copy_for_publish_gate(CLIENT, "run-b", approved["approval_id"], ["page-1"])
        with self.assertRaises(shapes.NotAuthorized):
            own_page.copy_for_publish_gate("client-b", RUN, approved["approval_id"], ["page-1"])
        gate = own_page.copy_for_publish_gate(CLIENT, RUN, approved["approval_id"], ["page-1", "page-2"])
        shapes.check_publish_gate(gate)
        self.assertEqual(set(gate), set(shapes.PUBLISH_GATE_KEYS))
        self.assertEqual(gate["approval_ref"], approved["approval_id"])
        record_path = Path(gate["store_folder"]) / f"{gate['approval_ref']}.json"
        self.assertTrue(record_path.is_file())
        record = self.six.read_record(gate["approval_ref"], gate["store_folder"])
        self.assertEqual(record["approval_ref"], approved["approval_id"])
        self.assertEqual(record["approval_id"], approved["approval_id"])
        self.assertEqual(record["allowed_write_target"], "approved_live_publication")
        self.assertIs(record["test_only"], False)
        self.assertIs(record["revoked"], False)
        self.assertEqual(record["kind"], "publish")
        self.assertEqual(record["action"], "page.publish")
        self.assertEqual(record["object_key"], "run-a:solo:A")
        self.assertEqual(record["location_id"], LOCATION)
        self.assertEqual(record["expires_at"], EXPIRES)
        self.assertEqual(record["page_ids"], ["page-1", "page-2"])
        self.assertEqual(record["approver"], OWNER_ID)
        self.assertEqual(record["plan_sha256"], approvals._fingerprint(approved))
        self.assertEqual(len(record["plan_sha256"]), 64)
        # Skill 44's approval record fields are all present; the class is honest about a terminal yes.
        for key in ("kind", "location_id", "action", "object_key", "plan_sha256", "approver",
                    "expires_at", "revoked", "verification_class"):
            self.assertIn(key, record)
        self.assertEqual(record["verification_class"], "local_terminal_owner_typed")
        self.assertNotEqual(record["verification_class"], "authenticated_platform_record")
        self.assertEqual(self.six.record_refusals(record, gate["approval_ref"], location_id=LOCATION,
                                                  page_id="page-2", now=T0.timestamp()), [])
        self.assertTrue(self.six.record_refusals(record, gate["approval_ref"], location_id=LOCATION,
                                                 page_id="page-3", now=T0.timestamp()))
        self.assertTrue(self.six.record_refusals(record, gate["approval_ref"], location_id="location-b",
                                                 page_id="page-1", now=T0.timestamp()))
        # After the one use, the copy cannot be made again.
        own_page.consume(CLIENT, approved["approval_id"])
        with self.assertRaises(shapes.NotAuthorized):
            own_page.copy_for_publish_gate(CLIENT, RUN, approved["approval_id"], ["page-1"])
        self.assertEqual(own_page.read(CLIENT, approved["approval_id"])["status"], "superseded")

    def test_the_frozen_approvals_interface_is_implemented_for_f03(self):
        own, approved = self.approved()
        self.assertEqual(own.module, "approvals")
        self.assertTrue(callable(own.read))
        self.assertTrue(callable(own.copy_for_publish_gate))
        shape = own.read(CLIENT, approved["approval_id"])
        shapes.check_approval(shape)
        self.assertEqual(set(shape), set(shapes.APPROVAL_KEYS))
        self.assertEqual(shape["status"], "approved")
        self.assertIsNone(own.read(CLIENT, "appr-does-not-exist"))
        self.assertIsNone(own.read("client-b", approved["approval_id"]))
        with self.assertRaises(shapes.NoClient):
            own.read("", approved["approval_id"])

    def test_shapes_are_the_frozen_ones(self):
        self.assertEqual(set(shapes.APPROVAL_REQUEST_KEYS),
                         {"kind", "action", "object", "plan", "audience", "amount", "expires_at", "undo"})
        self.assertEqual(set(shapes.APPROVAL_KEYS),
                         {"approval_id", "client_id", "location_id", "run_id", "request", "status",
                          "decided_by", "decided_at", "decided_in"})
        self.assertEqual(set(shapes.PUBLISH_GATE_KEYS), {"approval_ref", "store_folder"})
        self.assertEqual(set(shapes.GRANT_KEYS),
                         {"grant_id", "approval_id", "client_id", "location_id", "kind", "actor", "action",
                          "object", "amount", "expires_at", "recovery"})
        good = request()
        shapes.check_approval_request(good)
        with self.assertRaises(shapes.Refusal):
            shapes.check_approval_request(dict(good, extra=1))
        with self.assertRaises(shapes.Refusal):
            shapes.check_approval_request(dict(good, object={"kind": "page", "id": "p", "revision": 0}))
        with self.assertRaises(shapes.Refusal):
            shapes.check_approval(dict(
                approval_id="appr-1", client_id=CLIENT, location_id=LOCATION, run_id=RUN, request=good,
                status="approved", decided_by=None, decided_at=iso(T0), decided_in="terminal"))
        with self.assertRaises(shapes.Refusal):
            shapes.check_publish_gate({"approval_ref": "appr-1", "store_folder": "", "extra": 1})


if __name__ == "__main__":
    unittest.main()
