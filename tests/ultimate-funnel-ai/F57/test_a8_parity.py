"""F57-A8: the parity table has one word per way of working for everything a person can do, and the text never promises more."""
import re
import unittest

import support as S

PARITY = (S.STANDALONE / "PARITY.md").read_text(encoding="utf-8")
GUIDE = (S.STANDALONE / "GUIDE.md").read_text(encoding="utf-8")
FLAT = " ".join(GUIDE.split())
WORDS = ("Same", "Different", "Not there")
THINGS = {
    "start a campaign": "Start a campaign",
    "pages in two versions": "Pages by Skill 71",
    "the split test": "split test",
    "approvals": "Saying yes",
    "the board": "| The board |",
    "the campaign view": "Seeing the campaign",
    "scheduled checks": "on a clock",
    "the app": "The app",
}


def rows():
    found = []
    for line in PARITY.splitlines():
        if not line.startswith("|") or line.startswith("| ---") or line.startswith("| What a person"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 4:
            found.append(cells)
    return found


class Parity(unittest.TestCase):
    def test_a8_every_thing_a_person_can_do_has_a_row_with_three_words(self):
        found = rows()
        self.assertGreaterEqual(len(found), 12)
        for thing, marker in THINGS.items():
            with self.subTest(thing=thing):
                row = [cells for cells in found if marker in cells[0] or marker in ("| " + cells[0] + " |")]
                self.assertEqual(1, len(row), f"one row for {thing}")
                for cell in row[0][1:]:
                    self.assertTrue(any(cell.startswith(word) for word in WORDS), f"{thing}: {cell!r}")
                    self.assertGreater(len(cell.split(None, 1)[-1]), 0, "it says what is used in its place")

    def test_a8_the_three_ways_are_the_columns(self):
        header = [line for line in PARITY.splitlines() if line.startswith("| What a person")]
        self.assertEqual(1, len(header))
        self.assertEqual(["What a person can do", "OpenClaw", "claude-nine, paired", "claude-nine by itself"],
                         [c.strip() for c in header[0].strip("|").split("|")])

    def test_a8_every_row_leads_with_one_of_the_three_words(self):
        for cells in rows():
            for cell in cells[1:]:
                self.assertTrue(any(cell.startswith(word) for word in WORDS), f"{cells[0]}: {cell!r}")

    def test_a8_standalone_column_is_honest_where_it_differs(self):
        by = {cells[0]: cells for cells in rows()}
        self.assertTrue(by["The board"][3].startswith("Not there"))
        openclaw, paired, alone = by["The app (phase two)"][1:]
        self.assertTrue(openclaw.startswith("Same"))
        self.assertTrue(paired.startswith("Different"))
        self.assertTrue(alone.startswith("Not there"))
        for cell in (openclaw, paired):
            self.assertIn("once Funnel Studio is turned on", cell)
        for cell in (paired, alone):
            self.assertIn("through Command Center", cell)
        self.assertNotIn("not built", " ".join((openclaw, paired, alone)))
        self.assertIn("`studio/README.md`", paired)
        self.assertTrue((S.STANDALONE.parent / "studio" / "door.py").is_file(), "the paired cell stands on F122's door")
        yes = [cells for cells in rows() if cells[0] == "Saying yes"][0][3]
        self.assertTrue(yes.startswith("Different"))
        self.assertIn("weaker", yes)
        self.assertIn("terminal", yes)
        clocks = [cells for cells in rows() if "on a clock" in cells[0]][0][3]
        self.assertIn("checks run when you ask", clocks)

    def test_a8_the_skill_text_never_promises_more_than_the_table(self):
        forbidden = [r"the board (will|shows|shows up)", r"card (will|appears|shows)", r"approve .* in Command Center",
                     r"approval .* in Command Center", r"open (it in )?Command Center", r"board card"]
        for pattern in forbidden:
            self.assertIsNone(re.search(pattern, GUIDE, re.I), pattern)
        # Every mention of the board in the guide is about its absence.
        for sentence in (part.strip() for part in re.split(r"(?<=[.!?])\s+", FLAT)):
            low = sentence.lower()
            if "board" in low:
                self.assertTrue(any(w in low for w in ("no board", "never", "not there")), sentence)
        manifest = (S.STANDALONE / "PARITY.md").read_text()
        self.assertIn("a test fails when the skill's own text promises more than this table", manifest)


if __name__ == "__main__":
    unittest.main()
