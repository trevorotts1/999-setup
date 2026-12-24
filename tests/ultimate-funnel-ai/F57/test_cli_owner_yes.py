"""NINE-CLI: the owner's word by itself. An action only the owner may decide waits, the person types yes at their own
terminal to the exact words, and the same command with that yes is done, once.

The door is the engine's own (`Dispatcher.on_the_owners_word`).
"""
import json
import os
import shutil
import unittest
from unittest import mock

import cli_support as C
import support as S
from owner.approvals import question_lines

ANSWER = {"name": "offer_name", "value": "The steady week"}


class OwnerYes(unittest.TestCase):
    def setUp(self):
        self.dir = S.scratch("f57-word-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.data, self.home = self.dir / "data", self.dir / "home"
        self.home.mkdir()
        self.eng = S.engine(self.data)
        S.seed(self.eng)

    def answer(self, inputs=ANSWER, *more):
        return C.do(self.data, "offer.answer", inputs, *more)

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

    def test_long_words_are_shown_whole_and_their_yes_is_taken(self):
        long = {**ANSWER, "value": " ".join(f"word{number}" for number in range(280))}
        code, said = self.answer(long)
        self.assertEqual(0, code, said)
        plan = C.details(said)["plan"]
        self.assertGreater(len(plan), 2000)
        self.assertIn(f"What will happen: {plan}\n", said)
        code, shown = C.person_types(said, self.home)
        self.assertEqual(0, code, shown)
        self.assertIn(plan, shown, "the person sees every word at their own terminal")
        code, done = self.answer(long, "--approval", C.details(said)["approval_id"])
        self.assertEqual(0, code, done)
        self.assertEqual(long["value"], self.facts()["offer_name"])

    def test_words_nobody_can_be_shown_whole_are_refused(self):
        code, said = self.answer({**ANSWER, "value": "w" * 2600})
        self.assertEqual((4, {}), (code, self.facts()), said)
        self.assertEqual([], self.eng.approvals.pending(S.CLIENT))

    def test_a_character_nobody_can_see_is_written_out_in_the_question(self):
        lines = question_lines(S.CLIENT, S.LOCATION, S.RUN, S.publish_request(plan="Publish it.\x1b[2K\u202eNothing is sent, José."))
        self.assertEqual("What will happen: Publish it.\\u001b[2K\\u202eNothing is sent, José.", lines[0])


if __name__ == "__main__":
    unittest.main()
