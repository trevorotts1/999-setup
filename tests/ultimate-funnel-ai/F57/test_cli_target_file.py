"""NINE-CLI: `cli.py do --target-file` names what a step is about: the test for `finish.end` and `finish.promote`, the
account for `snapshot.plan` and its plan for `snapshot.install`.

The account's lists are played by a `caf` that answers with empty ones. The engine, the store and the yes are the real ones.
"""
import json
import shutil
import unittest

import cli_support as C
import support as S
from standalone.nine_host import ClaudeNineHost
from standalone.wiring import BY_HAND_LINE
from ufa.core.contracts import contract_tests

CUTOFF = "2026-12-22T14:00:00Z"
EMPTY_ACCOUNT = "#!/bin/bash\nprintf '%s' '[]'\n"


class TargetFile(unittest.TestCase):
    def setUp(self):
        self.dir = S.scratch("f57-target-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.data, self.home = self.dir / "data", self.dir / "home"
        self.home.mkdir()
        self.eng = S.engine(self.data)
        S.seed(self.eng)

    def named(self, content):
        path = self.dir / "target.json"
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return "--target-file", str(path)

    def test_a_test_is_named_for_finish_end_and_finish_promote(self):
        test = contract_tests.example("experiment", state="collecting", client_id=S.CLIENT, workspace_id=S.WORKSPACE, location_id=S.LOCATION, run_id=S.RUN)
        self.eng.store.put("experiment", test)
        name = test["experiment_id"]
        about = self.named({"kind": "experiment", "id": name})
        end = {"experiment_id": name, "cohort_cutoff": CUTOFF}
        code, said = C.do(self.data, "finish.end", end)
        self.assertEqual(4, code, said)
        self.assertIn("The command's target must be the experiment it names.", said)

        code, said = C.do(self.data, "finish.end", end, *about)
        self.assertEqual(0, code, said)
        self.assertEqual(CUTOFF, C.details(said)["cohort_cutoff"])
        [cohort] = self.eng.store.find(S.CLIENT, "test_cohort")
        self.assertEqual(CUTOFF, cohort["body"]["cohort_cutoff"])

        promote = {"experiment_id": name, "keep": "B", "decision_id": "decision-1", "release_id": "release-1", "baseline_revision": 1, "challenger_revision": 1}
        code, said = C.do(self.data, "finish.promote", promote)
        self.assertIn("The command's target must be the experiment it names.", said)
        code, said = C.do(self.data, "finish.promote", promote, *about)
        self.assertEqual(4, code, said)
        self.assertIn("the command names no owner approval\nAsk with approval.ask: kind traffic_routing, action split.finish", said, "the test is found, and the next thing asked for is the person's yes")

    def test_the_account_is_named_for_snapshot_plan_and_its_plan_for_snapshot_install(self):
        caf = self.dir / "skills/44-convert-and-flow-operator/tools/engine/caf"
        caf.parent.mkdir(parents=True)
        caf.write_text(EMPTY_ACCOUNT, encoding="utf-8")

        def host():
            return ClaudeNineHost(self.data, skills_root=self.dir / "skills",
                                  settings=S.settings(GOHIGHLEVEL_API_KEY="made-up", GOHIGHLEVEL_LOCATION_ID=S.LOCATION))
        code, said = C.do(self.data, "snapshot.plan", {}, host=host())
        self.assertEqual(4, code, said)
        self.assertIn("A plan is made for the client's own binding.", said)

        code, said = C.do(self.data, "snapshot.plan", {}, *self.named({"kind": "binding", "id": "binding-a"}), host=host())
        self.assertEqual(0, code, said)
        plan = C.details(said)
        self.assertGreater(plan["counts"]["create"], 0)

        code, asked = C.do(self.data, "approval.ask", {"request": plan["approval_request"]}, host=host())
        self.assertEqual(0, code, asked)
        code, shown = C.person_types(asked, self.home)
        self.assertEqual(0, code, shown)
        code, said = C.do(self.data, "snapshot.install", {}, *self.named({"kind": "binding", "id": plan["plan_id"]}),
                          "--approval", C.details(asked)["approval_id"], host=host())
        self.assertEqual(4, code, said)
        self.assertIn(BY_HAND_LINE, said, "the plan and the yes are found; Skill 44's write gate takes no yes typed here")

    def test_a_broken_target_file_is_refused_in_one_line_that_does_not_quote_it(self):
        for content, why in (("{private words", "--target-file is not JSON"), ("[]", "--target-file is not a JSON object")):
            self.assertEqual((4, f"refused: {why}\n"), C.do(self.data, "finish.end", {}, *self.named(content)))
        code, said = C.do(self.data, "campaign.go", {}, *self.named({"kind": "campaign"}))
        self.assertEqual(4, code, said)
        self.assertTrue(said.startswith("refused: "), said)


if __name__ == "__main__":
    unittest.main()
