"""NINE-CLI: the owner's word by itself. An action only the owner may decide waits, the person types yes at their own
terminal to the exact words, and the same command with that yes is done, once.

The engine's own door for this is onboarding's F60FU3 (`Dispatcher.on_the_owners_word`). Until the pack's engine copy has
it, `offer.answer` alone is answered here by a stand-in with the same answer; the yes, its store, the check of it, the
offer and the command line are the real ones. With the door in the engine copy the stand-in is not used.
"""
import json
import os
import shutil
import unittest
from datetime import timedelta
from unittest import mock

import cli_support as C
import support as S
from owner.approvals import question_lines
from ufa.core.contracts import records
from ufa.core.contracts.interfaces import NotAuthorized

ANSWER = {"name": "offer_name", "value": "The steady week"}


def with_the_owners_door(engine):
    dispatcher = engine.dispatcher
    if hasattr(dispatcher, "on_the_owners_word"):
        return engine
    real = dispatcher._handlers["offer.answer"]

    def answer(command):
        offer, asked = engine.intake.offer(command["client_id"], command["run_id"]), command["inputs"]
        thing = {"kind": "offer", "id": command["run_id"], **({"revision": offer["revision"]} if offer else {})}
        words = f"The offer's {asked['name']} is {json.dumps(asked['value'])}"
        if command["approval_refs"]:
            grant = engine.authority.check(command, "plan_build", thing)
            if engine.approvals.read(command["client_id"], grant["approval_id"])["request"]["plan"] != words:
                raise NotAuthorized("The owner's yes was for other words, so nothing was saved.")
            return real({**command, "principal": {"kind": "owner", "id": grant["actor"]}})
        request = {"kind": "plan_build", "action": command["action"], "object": thing, "plan": words, "audience": "Only the owner of this campaign",
                   "amount": None, "expires_at": records.time_text(engine.now() + timedelta(days=7)), "undo": "Nothing is saved without this yes."}
        waiting = dispatcher.submit(records.check("command", {
            **command, "command_id": command["command_id"] + "-ask", "request_key": command["request_key"] + "-ask", "action": "approval.ask",
            "target": {"kind": "campaign", "id": command["run_id"]}, "expected_revision": 1, "inputs": {"request": request}}))
        return records.result_for(command, "waiting_on_owner", f"I need the owner's yes first. {words}", dispatcher.at(), retry="after_owner",
                                  recovery_action="Show the owner the words in details.plan.", details={**waiting["details"], "plan": words})

    dispatcher._handlers["offer.answer"] = answer
    return engine


class OwnerYes(unittest.TestCase):
    def setUp(self):
        self.dir = S.scratch("f57-word-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.data, self.home = self.dir / "data", self.dir / "home"
        self.home.mkdir()
        self.eng = S.engine(self.data)
        S.seed(self.eng)

    def answer(self, inputs=ANSWER, *more):
        return C.do(self.data, "offer.answer", inputs, *more, prepared=with_the_owners_door)

    def facts(self):
        """What the store holds as said by the owner."""
        offer = self.eng.intake.offer(S.CLIENT, S.RUN)
        return {fact["name"]: fact["value"] for fact in offer["body"]["facts"] if fact["state"] == "confirmed"} if offer else {}

    def status(self, approval_id):
        return self.eng.approvals.read(S.CLIENT, approval_id)["status"]

    def test_the_words_wait_for_the_typed_yes_and_are_saved_once(self):
        code, said = self.answer()
        self.assertEqual(0, code, said)
        self.assertEqual({}, self.facts(), "nothing is saved without a yes")
        asked = C.details(said)
        approval_id = asked["approval_id"]
        self.assertIn(ANSWER["value"], asked["plan"])
        self.assertIn(f"What will happen: {asked['plan']}", said)
        self.assertIn(f"After the yes, send this same command again with: --approval {approval_id}", said)

        code, early = self.answer(ANSWER, "--approval", approval_id)
        self.assertEqual((4, {}), (code, self.facts()), early)

        code, shown = C.person_types(said, self.home)
        self.assertEqual(0, code, shown)
        self.assertIn(asked["plan"], shown, "the person sees the exact words at their own terminal")

        code, other = self.answer({**ANSWER, "value": "Another week"}, "--approval", approval_id)
        self.assertEqual((4, {}), (code, self.facts()), other)
        self.assertEqual("approved", self.status(approval_id), "a refused command uses no yes up")

        code, done = self.answer(ANSWER, "--approval", approval_id)
        self.assertEqual(0, code, done)
        self.assertEqual(ANSWER["value"], self.facts()["offer_name"])
        self.assertEqual("superseded", self.status(approval_id), "the yes is used up")

        before = self.eng.intake.offer(S.CLIENT, S.RUN)
        code, again = self.answer(ANSWER, "--approval", approval_id)
        self.assertEqual((4, before), (code, self.eng.intake.offer(S.CLIENT, S.RUN)), again)

    def test_a_no_or_a_yes_from_inside_a_session_saves_nothing(self):
        _, said = self.answer()
        approval_id = C.details(said)["approval_id"]
        code, shown = C.person_types(said, self.home, b"no\n")
        self.assertEqual(4, code, shown)
        line = C.yes_line(said)
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            code, refused = C.typed(self.data, *line[2:line.index("--data-dir")])
        self.assertEqual(4, code)
        self.assertIn("separate Terminal", refused)
        self.assertEqual("pending", self.status(approval_id))
        code, still = self.answer(ANSWER, "--approval", approval_id)
        self.assertEqual((4, {}), (code, self.facts()), still)

    def test_a_character_nobody_can_see_is_written_out_in_the_question(self):
        lines = question_lines(S.CLIENT, S.LOCATION, S.RUN, S.publish_request(plan="Publish it.\x1b[2K\u202eNothing is sent, José."))
        self.assertEqual("What will happen: Publish it.\\u001b[2K\\u202eNothing is sent, José.", lines[0])


if __name__ == "__main__":
    unittest.main()
