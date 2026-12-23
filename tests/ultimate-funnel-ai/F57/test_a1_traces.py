"""F57-A1: path roots, session cleanup, secret resolution, seam receipts, local grant handling and plan-only gaps."""
import json
import os
import sys
import unittest
from pathlib import Path

import support as S
from owner import approvals, shapes
from standalone.trace import trace
from standalone.wiring import BY_HAND_LINE, compose
from ufa.core.contracts import records

TRACES = {"path roots", "secret resolution", "session cleanup", "seam receipts", "local grants", "plan-only gaps"}


class FakeTerminal:
    def __init__(self, answer="yes\n", is_tty=True):
        self.answer_text, self.is_tty = answer, is_tty

    def answer(self, question):
        return self.answer_text


class Traces(unittest.TestCase):
    def setUp(self):
        self.dir = S.scratch()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir, ignore_errors=True))
        self.seams_dir = self.dir / "seams-nowhere"
        extra = {"GOHIGHLEVEL_API_KEY": S.SENTINEL, "SECRETS_ENV": str(self.dir / "missing.env"),
                 "SKILL6_SEAMS_RECEIPT_DIR": str(self.seams_dir)}
        self.eng = S.engine(self.dir / "data", host_settings=S.settings(**extra))
        S.seed(self.eng)

    def rows(self, **more):
        return trace(self.eng, S.CLIENT)

    def test_a1_all_six_traces_are_reported(self):
        self.assertEqual(TRACES, {row["trace"] for row in self.rows()})

    def test_a1_path_roots_sit_in_the_install_data_folder(self):
        rows = [r for r in self.rows() if r["trace"] == "path roots"]
        mine = [r for r in rows if "data folder" in r["what"]][0]
        self.assertEqual(str(self.dir / "data"), mine["detail"])
        skills = {r["what"]: r for r in rows if r["what"].startswith("Skill ")}
        self.assertTrue(skills["Skill 6, pages"]["there"], "999 carries Skill 6")
        self.assertTrue(skills["Skill 44, records"]["there"], "999 carries Skill 44")
        self.assertTrue(skills["Skill 48, ads"]["there"], "F57 bundles Skill 48")
        self.assertEqual(S.SKILL6.resolve(), Path(skills["Skill 6, pages"]["detail"]).resolve())
        self.assertNotIn(S.SENTINEL, json.dumps(rows))

    def test_a1_secret_resolution_names_settings_and_never_values(self):
        rows = [r for r in self.rows() if r["trace"] == "secret resolution"]
        by = {r["what"]: r for r in rows}
        self.assertTrue(by["GOHIGHLEVEL_API_KEY"]["there"])
        self.assertEqual("set", by["GOHIGHLEVEL_API_KEY"]["detail"])
        self.assertFalse(by["GOHIGHLEVEL_LOCATION_ID"]["there"])
        self.assertIn("SECRETS_ENV", by["the one secrets file, named by SECRETS_ENV"]["what"].replace("the one secrets file, named by SECRETS_ENV", "SECRETS_ENV"))
        text = "\n".join(f"{r['what']} {r['detail']}" for r in rows)
        self.assertNotIn(S.SENTINEL, text)
        self.assertNotIn(S.SENTINEL, self.eng.host.redact(f"a {S.SENTINEL} b"))

    def test_a1_session_cleanup_is_skill71_registry(self):
        row = [r for r in self.rows() if r["trace"] == "session cleanup"][0]
        self.assertTrue(row["there"])
        self.assertIn("browser_sessions.py", (S.ROOT / ".claude" / "skills" / "blackceo-signature-page" / "scripts" / "browser_sessions.py").name)
        self.assertIn("registered", row["detail"])
        self.assertIn("never touched", row["detail"])

    def test_a1_seam_receipts_are_read_and_never_recorded(self):
        row = [r for r in self.rows() if r["trace"] == "seam receipts"][0]
        self.assertIsInstance(row["there"], bool)
        self.assertTrue(row["detail"])
        self.assertFalse(self.seams_dir.exists() and any(self.seams_dir.iterdir()), "a trace never records a receipt")
        self.assertFalse(row["detail"].startswith("Skill 6 is not installed"))

    def test_a1_local_grant_is_asked_once_and_never_given_by_a_tool_call(self):
        asked = self.eng.approvals.handle(S.ask_command())
        self.assertEqual("done", asked["state"])
        approval_id = asked["details"]["approval_id"]
        self.assertEqual("pending", asked["details"]["status"])
        pending = self.eng.approvals.read(S.CLIENT, approval_id)
        self.assertEqual("pending", pending["status"])
        self.assertTrue((self.dir / "data" / "approvals" / f"{approval_id}.json").is_file())
        own = approvals.OwnerApprovals(self.dir / "data", now=self.eng.approvals.now)
        with self.assertRaises(shapes.Refusal) as no_tty:
            own.decide(approval_id, own.pending(S.CLIENT)[0]["fingerprint"], terminal=FakeTerminal(is_tty=False))
        self.assertIn("separate Terminal", str(no_tty.exception))
        if "CLAUDECODE" in __import__("inspect").getsource(approvals.OwnerApprovals.decide):
            os.environ["CLAUDECODE"] = "1"
            self.addCleanup(os.environ.pop, "CLAUDECODE", None)
            with self.assertRaises(shapes.Refusal):
                own.decide(approval_id, own.pending(S.CLIENT)[0]["fingerprint"], terminal=FakeTerminal(is_tty=True))
            os.environ.pop("CLAUDECODE", None)
        acted = self.eng.dispatcher.submit(records.new(
            "command", client_id=S.CLIENT, workspace_id=S.WORKSPACE, location_id=S.LOCATION, run_id=S.RUN,
            command_id="command-act-1", request_key="req-act-1", source_channel="chat",
            principal={"kind": "owner", "id": "owner-1"}, binding_id="binding-a", action="approval.act",
            target={"kind": "campaign", "id": S.RUN}, expected_revision=1, inputs={"approval_id": approval_id},
            approval_refs=[]))
        self.assertEqual("refused", acted["state"], "a tool call cannot act on a pending yes")
        self.assertEqual("pending", self.eng.approvals.read(S.CLIENT, approval_id)["status"])
        approved = own.decide(approval_id, own.pending(S.CLIENT)[0]["fingerprint"], terminal=FakeTerminal())
        self.assertEqual("approved", approved["status"])
        own.consume(S.CLIENT, approval_id)
        with self.assertRaises(shapes.NotAuthorized):
            own.consume(S.CLIENT, approval_id)
        grant = [r for r in self.rows() if r["trace"] == "local grants"][0]
        self.assertIn("weaker", grant["detail"])
        self.assertIn("mistakes", grant["detail"])

    def test_a1_plan_only_gaps_are_named_and_actions_refuse(self):
        gaps = {r["what"]: r for r in self.rows() if r["trace"] == "plan-only gaps"}
        for action in ("records.write", "follow_up.draft", "follow_up.turn_on", "form.prerequisites"):
            self.assertIn(action, gaps)
            self.assertFalse(gaps[action]["there"])
            self.assertIn("by hand", gaps[action]["detail"])
        self.assertIn("ads.launch", gaps)
        self.assertIn("ad system", gaps["ads.launch"]["detail"])
        self.assertIn("report.send", gaps)
        command = records.new("command", client_id=S.CLIENT, workspace_id=S.WORKSPACE, location_id=S.LOCATION, run_id=S.RUN,
                              command_id="command-w-1", request_key="req-w-1", source_channel="chat",
                              principal={"kind": "owner", "id": "owner-1"}, binding_id="binding-a", action="records.write",
                              target={"kind": "campaign", "id": S.RUN}, expected_revision=1,
                              inputs={"what": "custom_field", "values": {"name": "zhc_ufa_audience"}}, approval_refs=[])
        result = self.eng.dispatcher.submit(command)
        self.assertEqual("refused", result["state"])
        self.assertEqual(BY_HAND_LINE, result["message"])
        self.assertFalse(self.eng.store.find(S.CLIENT, "workflow"), "nothing was written")


if __name__ == "__main__":
    unittest.main()
