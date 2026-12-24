"""INT1FU5-A1: one engine, the real composition, with claude-nine's own yes, dispatcher, reader and reports."""
from __future__ import annotations

import shutil
import unittest

import support as S
from standalone.nine_host import ClaudeNineHost
from standalone.wiring import LocalApprovals, OneYesDispatcher, ReportsKeptHere
from ufa.campaign.composition import Engine
from ufa.campaign.composition.joins import Counting
from ufa.campaign.composition.looks import Skill71WithStoredLook
from ufa.campaign.composition.search_ads import AdsDoor


class OneEngine(unittest.TestCase):
    def setUp(self):
        self.dir = S.scratch("f57-one-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.eng = S.engine(self.dir / "data")
        S.seed(self.eng)

    def test_a1_it_is_the_pack_composition_with_this_machines_four_parts(self):
        self.assertIsInstance(self.eng, Engine)
        self.assertIsInstance(self.eng.host, ClaudeNineHost)
        self.assertIs(type(self.eng.approvals), LocalApprovals)
        self.assertIs(type(self.eng.dispatcher), OneYesDispatcher)
        self.assertIs(type(self.eng.scheduler), ReportsKeptHere)
        self.assertIs(self.eng.dispatcher.modules["approvals"], self.eng.approvals)
        self.assertIs(self.eng.skill06.approvals, self.eng.approvals)

    def test_a1_it_carries_the_compositions_joins_not_a_graph_of_its_own(self):
        self.assertIsInstance(self.eng.skill71, Skill71WithStoredLook)
        self.assertIsInstance(self.eng.ads, AdsDoor)
        self.assertIsInstance(self.eng.counting, Counting)
        for part in ("personas", "quiz", "finish", "snapshot_bindings", "own_actions", "full_funnel", "owner"):
            self.assertTrue(hasattr(self.eng, part), part)

    def test_a1_account_reader_is_this_machines_own(self):
        report = self.eng.access.report(S.CLIENT, "binding-a")
        self.assertEqual("unavailable", report["command_center"])
        self.assertIn("GOHIGHLEVEL_LOCATION_ID is not set.", report["missing_prerequisites"])


if __name__ == "__main__":
    unittest.main()
