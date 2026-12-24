"""INT1FU5-A2, A3, A4: claude-nine by itself answers the same live commands as the onboarding composition.

`onboarding_live_commands.json` is made from onboarding `ufa.campaign.composition.Engine` at the commit it names, the
one the pack's engine comes from: the live handlers of its dispatcher, as Fable's pass 3 probe reads them. On the base branch the standalone wiring answered 50 of the 70 names there were then;
the twenty listed in MISSING_ON_BASE were the difference. The parity table's "Same" rows and the guide
are checked against the installed copy's own live list, and every row of the table names the live commands
it stands on (MAINN1).
"""
from __future__ import annotations

import json
import re
import shutil
import unittest
from pathlib import Path

import cli_support as C
import support as S
from standalone.wiring import BY_HAND_LINE
from ufa.core.contracts import tables

FIXTURE = Path(__file__).with_name("onboarding_live_commands.json")
MISSING_ON_BASE = (
    "ads.match_page", "ads.plan_search", "audiences.decide", "audiences.propose", "campaign.start",
    "chooser.build", "finish.end", "finish.operator_required", "finish.promote", "full_funnel.start",
    "offer.answer", "pages.check_set", "pages.plan", "quiz.build", "quiz.install", "quiz.publish",
    "snapshot.install", "snapshot.plan", "snapshot.retire", "test.decide",
)
# What each row that says "Same" in the claude-nine by itself column stands on.
SAME_NEEDS = {
    "Start a campaign from one sentence": ("campaign.start",),
    "Pages by Skill 71 with design system 2 and the look": ("page.build", "page.check"),
    "Ads by Skill 48 and one paid picture job": ("ads.propose", "ads.write", "picture.make"),
    "Propose and confirm audiences": ("audiences.propose", "audiences.decide"),
    "Match an ad to its page": ("ads.match_page",),
    "Plan Search ads": ("ads.plan_search",),
    "The chooser: one address that sends each visitor to the right page": ("chooser.build",),
    "Plan and check the page set": ("pages.plan", "pages.check_set"),
    "The one-question quiz": ("quiz.build", "quiz.install", "quiz.publish"),
    "Two versions of every audience page, and Convert & Flow's own split test":
        ("page.build_version_b", "test.register", "convert_flow.split_step", "split.start", "split.finish"),
    "Lift the lock that a failed put-back leaves on a page": ("page.unlock",),
}
# What every other row stands on. Only a row whose by-itself cell says "Not there" has none.
OTHER_NEEDS = {
    "Fields, tags and workflows through `caf`": ("records.write", "form.prerequisites"),
    "Decide a test": ("test.register", "test.give_numbers", "test.decide"),
    "Finish a campaign": ("split.finish", "finish.end", "finish.promote"),
    "Install the snapshot": ("snapshot.plan", "snapshot.install"),
    "The review of a drafted follow-up": ("follow_up.review",),
    "The whole funnel, stage by stage": ("full_funnel.start", "full_funnel.mark"),
    "Saying yes": ("approval.ask",),
    "Seeing the campaign": ("campaign.open_workspace",),
    "The daily count, alerts and the weekly report on a clock": ("report.send",),
    '"Let me drive"': ("campaign.set_mode",),
    "The board": (),
    "Work orders to department agents": (),
    "The app (phase two)": (),
}
NEEDS = {**SAME_NEEDS, **OTHER_NEEDS}
# The rows that name their commands in the table itself.
NAMED_IN_TABLE = (
    "Propose and confirm audiences", "Plan and check the page set", "Match an ad to its page", "Plan Search ads",
    "The chooser: one address that sends each visitor to the right page", "The one-question quiz", "Decide a test",
    "Install the snapshot", "Finish a campaign", "Lift the lock that a failed put-back leaves on a page",
    "The review of a drafted follow-up", "The whole funnel, stage by stage",
)


def live_commands(engine):
    """Every command the composed dispatcher has a real handler for (the probe Fable's pass 3 used)."""
    table = tables.actions()
    found = []
    for name in sorted(set(table) | set(engine.dispatcher._handlers)):
        handler = engine.dispatcher._handlers.get(name)
        if handler is not None and getattr(handler, "__name__", "") != "_not_here":
            found.append(name)
    return found


def parity_rows():
    text = (S.STANDALONE / "PARITY.md").read_text(encoding="utf-8")
    rows = []
    for line in text.splitlines():
        if not line.startswith("|") or line.startswith("| ---") or line.startswith("| What a person"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        rows.append(cells)
    return rows


def commands_in(text, live):
    """Every action-like name in a text: a namespace of the live list, a dot and a word."""
    namespaces = sorted({name.split(".", 1)[0] for name in live}, key=len, reverse=True)
    pattern = re.compile(r"\b(" + "|".join(re.escape(part) for part in namespaces) + r")\.[a-z][a-z0-9_]*\b")
    return sorted({found.group(0) for found in pattern.finditer(text)})


class ParityCommands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = S.scratch("f57-parity-")
        cls.eng = S.engine(cls.dir / "data")
        cls.live = live_commands(cls.eng)
        cls.fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, True)

    def test_a2_the_live_command_list_equals_the_onboarding_composition(self):
        manifest = json.loads((S.STANDALONE / "pack-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["engine"]["commit"], self.fixture["commit"])
        self.assertEqual(74, self.fixture["count"])
        self.assertEqual(74, len(self.fixture["commands"]))
        self.assertEqual(self.fixture["commands"], self.live)

    def test_a2_the_twenty_missing_names_are_all_live(self):
        self.assertEqual(20, len(MISSING_ON_BASE))
        self.assertEqual([], [name for name in MISSING_ON_BASE if name not in self.live])
        self.assertEqual([], [name for name in MISSING_ON_BASE if name not in self.fixture["commands"]])

    def test_a2_every_table_action_and_the_composition_commands_are_live(self):
        table = sorted(tables.actions())
        self.assertEqual(table, sorted(name for name in self.live if name in tables.actions()))
        self.assertEqual(74, len(self.live))
        self.assertEqual(74 - len(table), len([name for name in self.live if name not in tables.actions()]))
        self.assertEqual(self.live, sorted(set(self.live)))

    def test_a3_the_engine_copy_holds_the_composition_and_not_the_other_host(self):
        manifest = json.loads((S.STANDALONE / "pack-manifest.json").read_text(encoding="utf-8"))
        prefix = ".claude/skills/ultimate-funnel-ai/standalone/engine/86-ultimate-funnel-ai/"
        for part in ("__init__.py", "engine.py", "joins.py", "looks.py", "own_actions.py", "search_ads.py"):
            self.assertIn(prefix + "ufa/campaign/composition/" + part, manifest["files"])
        self.assertNotIn(prefix + "ufa/adapters/access/host.py", manifest["files"])
        self.assertFalse((S.ENGINE / "ufa/adapters/access/host.py").exists())
        self.assertEqual("ufa/adapters/access/host.py", manifest["engine"]["left_out"])
        self.assertEqual(["ufa", "kits", "pages", "workflows"], manifest["engine"]["parts"])

    def test_a4_every_same_row_is_true_of_the_installed_commands(self):
        by = {cells[0]: cells for cells in parity_rows()}
        same = sorted(name for name, cells in by.items() if cells[3].startswith("Same"))
        self.assertEqual(sorted(SAME_NEEDS), same, "a new Same row needs its commands named here")
        for thing, needed in SAME_NEEDS.items():
            with self.subTest(thing=thing):
                self.assertTrue(by[thing][3].startswith("Same"))
                self.assertEqual([], [name for name in needed if name not in self.live])

    def test_every_row_stands_on_a_live_command_or_says_not_there(self):
        rows = parity_rows()
        self.assertEqual(sorted(NEEDS), sorted(cells[0] for cells in rows), "a new row needs its commands named here")
        for thing, _, _, alone in rows:
            with self.subTest(thing=thing):
                self.assertEqual(alone.startswith("Not there"), not NEEDS[thing], "only a Not there row has no command")
                self.assertEqual([], [name for name in NEEDS[thing] if name not in self.live])
                self.assertEqual([], [name for name in commands_in(alone, self.fixture["commands"]) if name not in self.live])
                if thing in NAMED_IN_TABLE:
                    self.assertEqual([], [name for name in NEEDS[thing] if f"`{name}`" not in alone])

    def test_the_writes_of_the_caf_row_are_refused_and_done_by_hand(self):
        data = self.dir / "by-hand"
        S.seed(S.engine(data))
        for name in OTHER_NEEDS["Fields, tags and workflows through `caf`"]:
            with self.subTest(command=name):
                code, said = C.do(data, name, tables.actions()[name]["example"]["inputs"])
                self.assertEqual(4, code, said)
                self.assertIn(BY_HAND_LINE, said)

    def test_the_rows_of_the_newest_commands_say_what_happens_here(self):
        data = self.dir / "newest"
        eng = S.engine(data)
        S.seed(eng)
        code, said = C.do(data, "page.unlock", {"page_key": "solo"})
        self.assertEqual(0, code, said)
        self.assertIn("The page solo was not locked.", said)
        code, said = C.do(data, "follow_up.review", {"page_key": "solo", "review": {
            "workflow_id": "workflow-1", "builder_model": "writer-model", "reviewer_model": "reviewer-model", "passed": True, "qc": {"exit_code": 0}}})
        self.assertEqual(4, code, said)
        self.assertIn("no follow-up wiring record for 'solo'", said)
        code, said = C.do(data, "follow_up.draft", tables.actions()["follow_up.draft"]["example"]["inputs"])
        self.assertEqual((4, True), (code, BY_HAND_LINE in said), said)
        code, said = C.do(data, "full_funnel.start", {"offer_revision": 1})
        self.assertEqual(4, code, said)
        self.assertIn("Only the CEO creates the full-funnel epic", said)
        code, said = C.do(data, "full_funnel.mark", {"stage": "P0", "status": "failed", "reason": "Not made here."})
        self.assertEqual(4, code, said)
        self.assertIn("no full-funnel epic is stored for this run", said)

    def test_the_gap_named_under_the_table_is_still_there(self):
        """When this fails the engine was repaired: PARITY.md then says so, and this test goes."""
        data = self.dir / "gap"
        S.seed(S.engine(data))
        about = self.dir / "ad-set.json"
        about.write_text(json.dumps({"kind": "ad_set", "id": "ad-set-1"}), encoding="utf-8")
        inputs = {**tables.actions()["ads.choose"]["example"]["inputs"], "ad_set_id": "ad-set-1"}
        code, said = C.do(data, "ads.choose", inputs, "--target-file", str(about))
        self.assertEqual(4, code, said)
        self.assertIn("Only the owner picks the ads", said)
        gaps = (S.STANDALONE / "PARITY.md").read_text(encoding="utf-8").split("## What does not work yet, in all three ways")[1]
        for name in ("pages.plan", "ads.choose", "picture.make"):
            self.assertIn(f"`{name}`", gaps)

    def test_a4_guide_names_only_commands_the_installed_copy_has(self):
        guide = (S.STANDALONE / "GUIDE.md").read_text(encoding="utf-8")
        named = commands_in(guide, self.live)
        self.assertTrue(named, "the guide names the engine's commands")
        self.assertIn("page.build", named)
        self.assertEqual([], [name for name in named if name not in self.live])


if __name__ == "__main__":
    unittest.main()
