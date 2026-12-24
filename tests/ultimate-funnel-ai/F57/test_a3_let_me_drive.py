"""F57-A3: with no Command Center, "let me drive" gets the sentence once, and the mode command is the same."""
import json
import unittest

import support as S
from ufa.campaign.commands import doors
from ufa.core.contracts import records

NO_APP = "The app is not turned on for you yet. I can do it here."


class LetMeDrive(unittest.TestCase):
    def setUp(self):
        self.dir = S.scratch()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir, ignore_errors=True))
        self.eng = S.engine(self.dir / "data")
        S.seed(self.eng)
        self.accounts = self.eng.store.find(S.CLIENT, "binding")
        self.assertEqual(1, len(self.accounts))

    def command(self, **what):
        return doors.command_for(self.eng.store, S.CLIENT, S.RUN, binding_id=self.accounts[0]["binding_id"],
                                 principal={"kind": "agent", "id": "claude-nine"}, source_channel="chat",
                                 request_key="chat-1", origin={"door": "claude-nine"}, **what)

    def said(self):
        return [text for _, text in self.eng.host.messages(S.CLIENT)]

    def test_a3_mode_command_is_the_frozen_one_paired_mode_uses(self):
        self.assertEqual(("campaign.set_mode", {"working_mode": "drive_it_myself"}), doors.understood("let me drive"))
        schema = json.loads((S.SKILL / "paired" / "command_schema.json").read_text())
        self.assertIn("submit", schema["operations"], "paired mode submits the same frozen command")
        actions = json.loads((S.ENGINE / "ufa/core/contracts/actions.json").read_text())["actions"]
        self.assertEqual("dispatcher", actions["campaign.set_mode"]["module"])
        cmd = self.command(said="let me drive")
        records.check("command", cmd)
        self.assertEqual({"working_mode": "drive_it_myself"}, cmd["inputs"])
        result = self.eng.dispatcher.submit(cmd)
        self.assertEqual("done", result["state"])
        self.assertEqual({"working_mode": "drive_it_myself"}, result["details"])
        self.assertEqual("drive_it_myself", self.eng.store.get(S.CLIENT, "campaign", S.RUN)["working_mode"])
        modes = [e for e in self.eng.store.events(S.CLIENT, S.RUN) if e["event_type"] == "mode"]
        self.assertEqual(["drive_it_myself"], [e["body"]["working_mode"] for e in modes])
        swap = self.command(said="do it for me")
        swap["command_id"], swap["request_key"] = "command-2", "chat-2"
        done = self.eng.dispatcher.submit(swap)
        self.assertEqual({"working_mode": "do_it_for_me"}, done["details"])
        self.assertEqual("do_it_for_me", self.eng.store.get(S.CLIENT, "campaign", S.RUN)["working_mode"])

    def test_a3_open_workspace_says_the_exact_sentence(self):
        result = self.eng.dispatcher.submit(self.command(said="open my campaign"))
        self.assertEqual("done", result["state"])
        self.assertEqual(NO_APP, result["details"]["say"])
        self.assertFalse(result["details"]["app_turned_on"])
        self.assertIsNone(result["details"]["open_path"])
        report = self.eng.access.report(S.CLIENT, "binding-a")
        self.assertEqual("unavailable", report["command_center"])
        self.assertIn("Command Center view unavailable", report["flags"])

    def test_a3_the_sentence_is_said_once(self):
        self.eng.host.say_once(S.CLIENT, NO_APP)
        self.eng.host.say_once(S.CLIENT, NO_APP)
        self.eng.dispatcher.submit(self.command(said="let me drive"))
        self.eng.host.say_once(S.CLIENT, NO_APP)
        self.assertEqual([NO_APP], self.said())
        self.assertEqual([NO_APP], self.eng.host.unread(S.CLIENT))
        self.assertEqual([], self.eng.host.unread(S.CLIENT), "said once, then not again")


if __name__ == "__main__":
    unittest.main()
