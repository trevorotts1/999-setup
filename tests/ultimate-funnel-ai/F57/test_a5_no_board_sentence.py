"""F57-A5: with no Command Center the skill says the board sentence once and never promises a board, card or approval there."""
import re
import shutil
import unittest

import support as S

NO_BOARD = "There is no board here. Say 'show my campaign' to see where things stand."
GUIDE = (S.STANDALONE / "GUIDE.md").read_text(encoding="utf-8")
FLAT = " ".join(GUIDE.split())
SENTENCES = [part.strip() for part in re.split(r"(?<=[.!?])\s+", FLAT) if part.strip()]
NEGATED = ("no board", "no card", "never", "not there", "nothing", "without", "no app", "no command center")


class NoBoard(unittest.TestCase):
    def test_a5_the_guide_says_the_sentence_once(self):
        self.assertEqual(1, FLAT.count(NO_BOARD))
        self.assertEqual(1, FLAT.count("never promises a card"))

    def due(self, eng):
        eng.scheduler.configure(S.CLIENT)
        record = eng.store.get(S.CLIENT, "schedule", "schedule")
        body = __import__("copy").deepcopy(record["body"])
        for entry in body["jobs"].values():
            entry["next_due_at"] = "2026-12-20T00:00:00Z"
        eng.store.put("schedule", {**record, "revision": record["revision"] + 1, "body": body})

    def test_a5_the_running_skill_says_it_once(self):
        folder = S.scratch()
        self.addCleanup(shutil.rmtree, folder, True)
        eng = S.engine(folder / "data")
        S.seed(eng)
        self.due(eng)
        summary = eng.scheduler.tick(S.CLIENT)
        self.assertIsNotNone(summary)
        self.assertTrue(summary["ran"], summary)
        first = eng.host.unread(S.CLIENT)
        self.assertEqual(1, first.count(NO_BOARD))
        eng.scheduler.tick(S.CLIENT)
        self.assertEqual([], eng.host.unread(S.CLIENT), "said once and never again")
        self.assertEqual(1, [text for _, text in eng.host.messages(S.CLIENT)].count(NO_BOARD))
        self.assertFalse([text for _, text in eng.host.messages(S.CLIENT) if "Command Center view unavailable" in text],
                         "the engine's Command Center wording never reaches the person here")

    def test_a5_the_skill_text_never_promises_a_board_card_or_approval_there(self):
        offenders = []
        for sentence in SENTENCES:
            if re.search(r"\b(card|cards|board|Command Center)\b", sentence) and not any(word in sentence.lower() for word in NEGATED):
                offenders.append(sentence)
        self.assertEqual([], offenders)
        for path in (S.SKILL48 / "SKILL.md", S.SKILL48 / "INSTRUCTIONS.md", S.SKILL48 / "DEPENDENCY-MANIFEST.md"):
            text = path.read_text(encoding="utf-8")
            for number, line in enumerate(text.splitlines(), 1):
                if re.search(r"Command Center (board|view|approval)", line, re.I) and not any(
                        word in line.lower() for word in ("no-op", "none", "without", "no ", "never")):
                    offenders.append(f"{path.name}:{number}: {line}")
        self.assertEqual([], offenders)


if __name__ == "__main__":
    unittest.main()
