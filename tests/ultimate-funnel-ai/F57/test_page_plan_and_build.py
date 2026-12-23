"""FINALN1 part 2: the installed cli.py builds a page, plans and checks the page set, and builds the one-question
quiz. It also shows where the decision, the split and the finish of a planned test stop.

A scratch home, the real pack.py install, and every step under test typed as `cli.py do`, a process of its own.
Real: the installed engine, host and store, Skill 71's write_intake.py, assemble_page.py and build_version_b.py, the
shared page assembler, the learning ledger and the quiz's tokens, all as pack.py installed them. Played in the installed
copy, because they are a browser or a second model: the answer of the three measured checks (a check that reads the
client's brand still opens it), the pictures render_page.py takes, and the look. The owner's own answers about the offer
and the groups are given to the same store as the owner: how a yes reaches them from this terminal is another test's work.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import cli_support as C
import support as S
from test_a6_real_walk import _on_a_terminal
from ufa.campaign.commands import doors

SHARED = S.ROOT / "installer-registration" / "helpers" / "shared-utils"
OWNER = "Fixture Own Your Week"  # the client's business: its brand is filed under it, not under the client id
AT_THE_END = 'if __name__ == "__main__":\n'
PASSES = "def main():\n    print('PASS')\n\n\n"
BRANDED = "def main():\n    open(sys.argv[sys.argv.index('--brand') + 1]).close()\n    print('PASS')\n\n\n"
RESOLVED = "def main():\n    import brand_colors\n    open(brand_colors.brand_path(sys.argv[1])).close()\n    print('PASS')\n\n\n"
PICTURE = '''def main(argv=None):
    from PIL import Image
    out, width = Path(argv[argv.index("--out") + 1]), int(argv[argv.index("--widths") + 1])
    out.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (width, 2000), "white").save(out / f"{width}.png")
    return 0


'''
LOOK = '''def main():
    import hashlib, render_page
    run_dir, only = Path(sys.argv[1]), "--look-only" in sys.argv
    look = run_dir / "private/visual-check" / ("look-only" if only else "responsive-html")
    look.mkdir(parents=True, exist_ok=True)
    given = [item.split("=", 1) for flag, item in zip(sys.argv, sys.argv[1:]) if flag == "--picture"]
    if not only:
        for width in ("390", "1440"):
            render_page.main(["", "--out", str(look / f"render/full-{width}"), "--widths", width])
    seen = [{"role": role, "sha256": hashlib.sha256((run_dir / path).read_bytes()).hexdigest()} for role, path in given]
    (look / "round-1.json").write_text(json.dumps(
        {"status": "passed", "average": 8.8, "failing_lines": [], "automatic_fails": [], "pictures": seen}))


'''
SKILL71, CONVERSION = "blackceo-signature-page/scripts/", "shared-utils/signature_launch/design/conversion/"
PLAYED = {SKILL71 + "validate_page.py": BRANDED, SKILL71 + "validate_design.py": RESOLVED,
          SKILL71 + "render_page.py": PICTURE, SKILL71 + "visual_repair.py": LOOK, CONVERSION + "conversion_check.py": PASSES}
ANSWERS = {"offer_name": "Own Your Week", "primary_action": "Register", "quality_outcome": "Attended",
           "terms": "No card needed today.", "start_date": "none", "brand_colour": "#101828"}
PROFILE = """**QID:** company_name
**A:** Example Company
---
**QID:** ideal_customer
**A:** Solo founders — Stop being the whole company; Creators — Turn your followers into revenue
---
"""


def design_fixture(skills):
    """The page assembler's own test run folder: a made-up client's answers and what Skill 71's earlier stages leave."""
    path = skills / "shared-utils" / "signature_launch" / "design" / "tests" / "test_assemble.py"
    spec = importlib.util.spec_from_file_location("f57_design_fixture", path)
    module = importlib.util.module_from_spec(spec)
    # It reads two skills by the folder names of its own repository, and only while it loads.
    links = {skills / "71-blackceo-signature-page": "blackceo-signature-page", skills / "06-ghl-install-pages": "ghl-install-pages"}
    for link, name in links.items():
        link.symlink_to(skills / name)
    try:
        spec.loader.exec_module(module)
    finally:
        for link in links:
            link.unlink()
    return module.Fixture


class PagePlanAndBuild(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.base = S.scratch("f57-pages-")
        cls.addClassCleanup(shutil.rmtree, cls.base, True)
        cls.home, cls.root = cls.base / "home", cls.base / "root"
        cls.home.mkdir(), cls.root.mkdir()
        done = subprocess.run([sys.executable, "-I", "-B", str(S.STANDALONE / "pack.py"), "install", "--home", str(cls.home),
                               "--config-root", str(cls.root)], env=S.clean_env(cls.home), capture_output=True, text=True, timeout=600)
        if done.returncode:
            raise AssertionError("the pack was not installed: " + done.stderr[-3000:])
        cls.skills = cls.root / "skills"
        for name, played in PLAYED.items():
            path = cls.skills / name
            text = path.read_text(encoding="utf-8")
            if text.count(AT_THE_END) != 1:
                raise AssertionError(f"{name} no longer ends in its main block")
            path.write_text(text.replace(AT_THE_END, played + AT_THE_END), encoding="utf-8")
        cls.fixture_class = staticmethod(design_fixture(cls.skills))

    def setUp(self):
        self.data = S.scratch("f57-pages-data-")
        self.addCleanup(shutil.rmtree, self.data, True)

    # ---- what is typed ------------------------------------------------------------------------------------------
    def cli(self, *args, code=0):
        done = subprocess.run([sys.executable, "-I", "-B", str(self.skills / "ultimate-funnel-ai/standalone/cli.py"), *args],
                              env=S.clean_env(self.home, {"UFA_OWNER_DATA_DIR": str(self.data)}), cwd=str(self.base),
                              capture_output=True, text=True, timeout=900)
        self.assertEqual(code, done.returncode, f"{args}\n{done.stdout[-3000:]}\n{done.stderr[-3000:]}")
        return done.stdout + done.stderr

    def do(self, action, inputs, *more, code=0):
        return self.cli("do", "--client-id", S.CLIENT, "--run-id", S.RUN, "--action", action, "--inputs", json.dumps(inputs), *more, code=code)

    def typed_yes(self, action, test):
        """The person's yes for one step on one test, typed on a pseudo-terminal; its id."""
        said = self.do("approval.ask", {"request": {
            "kind": "traffic_routing", "action": action, "object": {"kind": "experiment", "id": test["experiment_id"], "revision": test["revision"]},
            "plan": f"Carry out {action} for this test.", "audience": "Visitors of the page", "amount": None,
            "expires_at": "2030-01-01T00:00:00Z", "undo": "The page goes back to one version."}})
        code, shown = _on_a_terminal(C.yes_line(said), self.home, {"UFA_OWNER_DATA_DIR": str(self.data)})
        self.assertEqual(0, code, shown)
        return C.details(said)["approval_id"]

    def start(self):
        self.cli("start", "--client-id", S.CLIENT, "--run-id", S.RUN, "--location-id", S.LOCATION, "--location-name", "Example Company",
                 "--offer", "Own Your Week", "--timezone", "America/New_York", "--currency", "USD", "--domain", "www.example.com")
        self.run_dir = self.data / "workspace" / "runs" / S.CLIENT / S.RUN

    # ---- what the client and Skill 71's earlier stages left in the run folder --------------------------------------
    def answered_intake(self, kind, form):
        fixture = self.fixture_class(self.run_dir, kind, form, temperature="cold")
        fixture.write("intake.json", {**fixture.intake, "brand_owner": OWNER})
        if not (self.run_dir / "font-action-plan/font-map.json").exists():
            fixture.write("font-action-plan/font-map.json", {"fonts": fixture.brand["fonts"]})
        photo = self.run_dir / fixture.brand["founder_photos"]
        photo.parent.mkdir(parents=True, exist_ok=True)
        photo.write_bytes(b"\x89PNG\r\n\x1a\nphoto")
        return fixture

    # ---- what the store holds ----------------------------------------------------------------------------------
    def engine(self):
        return S.compose(self.data, host=S.ClaudeNineHost(self.data, settings=S.settings()))

    def kept(self, kind):
        return self.engine().store.find(S.CLIENT, kind)

    def as_owner(self, action, inputs):
        engine = self.engine()
        result = engine.dispatcher.submit(doors.command_for(
            engine.store, S.CLIENT, S.RUN, binding_id=f"binding-{S.LOCATION}", source_channel="chat",
            principal={"kind": "owner", "id": "owner-1"}, request_key=f"owner-{action}-{len(json.dumps(inputs))}-{inputs.get('name')}",
            origin={"door": "claude-nine"}, action=action, inputs=inputs, target={"kind": "campaign", "id": S.RUN}))
        self.assertEqual("done", result["state"], result["message"])
        return result["details"]

    def owner_confirms_offer_and_groups(self):
        self.run_dir.joinpath("profile").mkdir(parents=True, exist_ok=True)
        (self.run_dir / "profile/workforce-interview-answers.md").write_text(PROFILE, encoding="utf-8")
        self.do("offer.read_profile", {})
        for name, value in ANSWERS.items():
            after = self.as_owner("offer.answer", {"name": name, "value": value})
        while after["next_question"]:
            after = self.as_owner("offer.answer", {"name": after["next_question"]["name"]})
        self.assertTrue(after["confirmed"])
        self.do("audiences.propose", {})
        [groups] = self.kept("audience_set")
        self.as_owner("audiences.decide", {"decisions": [{"tag": one["tag"], "decision": "keep"} for one in groups["body"]["audiences"]]})
        return [one["tag"] for one in groups["body"]["audiences"]]

    # ---- the walks -------------------------------------------------------------------------------------------------
    def test_a_page_is_built_by_the_installed_cli_with_the_real_skill_71_scripts(self):
        self.start()
        fixture = self.answered_intake("sales", "standard")
        self.assertFalse((self.run_dir / "responsive-html").exists(), "no page is laid ready")
        said = self.do("page.build", {
            "page_key": "solo", "page_kind": "sales", "promise_id": "promise-1", "offer_revision": 1, "design_system": 2,
            "visitor_temperature": "cold", "ad_match_brief": None, "form_id": None, "picture_limit": 0, "picture_approval_id": None})
        self.assertIn("Built page solo, version A, revision 1; the look passed.", said)
        [page] = self.kept("page_revision")
        self.assertEqual((f"{S.RUN}:solo:A", 1, False), (page["record_id"], page["revision"], page["body"]["needs_look"]))
        built = fixture.built()["files"]  # the real assembler, asked once more on the same run
        html = (self.data / "workspace" / page["body"]["html_file"]).read_text(encoding="utf-8")
        self.assertEqual(built["responsive-html/index.html"], html, "the stored page is the assembler's page")
        intake = json.loads((self.run_dir / "intake.json").read_text(encoding="utf-8"))
        self.assertEqual((OWNER, "private/brand.json"), (intake["brand_owner"], intake["brand_file"]),
                         "Skill 71's real intake kept what the client already chose")

    def test_the_page_set_is_planned_and_checked_and_the_quiz_is_made_from_the_plan(self):
        self.start()
        fixture = self.answered_intake("opt_in", "long-form")
        tags = self.owner_confirms_offer_and_groups()
        self.assertEqual(2, len(tags))
        # Each group has words of its own. With the same words twice the second group's version B "changes nothing": the
        # engine builds its version A on the run's words as the first group's version B left them (to repair in onboarding).
        for number, tag in enumerate(tags, 1):
            words = f"Save your place for steady week {number}."
            fixture.write(f"page/{tag.replace('-', '_')}/version-b-changes.json", {"form_headline": words})
            fixture.write(f"page/{tag.replace('-', '_')}/version-b-approved-copy.md", words + "\n")
        quiz = {"brand_file": "private/brand.json", "questions": [{"question": "Which sounds most like you?", "options": [
            {"label": f"This one: {number}", "tag": tag} for number, tag in enumerate(tags, 1)]}]}
        self.assertIn("there is no page plan for this campaign", self.do("quiz.build", quiz, code=4))

        self.assertIn("2 pages are planned, each in two versions with one test that has not started.",
                      self.do("pages.plan", {"promise_id": "promise-1"}))
        [plan] = self.kept("page_plan")
        self.assertEqual(tags, [one["tag"] for one in plan["body"]["audiences"]])
        self.assertEqual({"B0"}, {one["test"]["idea"] for one in plan["body"]["audiences"]}, "the ledger's first untested idea")
        self.assertEqual(2, len(self.kept("experiment")))

        [main] = [one for one in self.kept("page_revision") if one["record_id"] == f"{S.RUN}:main:A"]
        if main["body"]["needs_look"]:  # the one question was added after its look
            self.assertIn("Page main version A has no passing look receipt.", self.do("pages.check_set", {}, code=4))
            self.do("page.check", {"page_key": "main", "version": "A", "revision": main["revision"], "with_look": True, "look_only": False})
        self.assertIn("Every page has passed its look, and every group's page has its version B.", self.do("pages.check_set", {}))

        self.assertIn("The quiz is built and has passed its look. It is not installed.", self.do("quiz.build", quiz))
        [made] = self.kept("quiz")
        self.assertEqual(sorted([*tags, "default"]), sorted(made["body"]["result_links"]))
        self.assertEqual(("passed", 2), (made["body"]["look_receipt"]["status"], made["body"]["path_count"]))

        test = self.kept("experiment")[0]
        self.the_test_is_registered_and_its_decision_stops(test)
        self.the_split_and_the_finish_stop(test)

    def the_test_is_registered_and_its_decision_stops(self, test):
        plan = {"page_key": test["route"]["page_key"], "baseline_revision": test["baseline"]["revision"],
                "challenger_revision": test["challenger"]["revision"], "metric": test["outcome"]["metric"],
                "min_gain_points": test["outcome"]["min_gain_points"], "outcome_window_days": test["outcome"]["window_days"],
                **test["stopping_rule"], **{name: test[name] for name in ("version_b", "baseline_rate", "spend_limit", "quality")}}
        about = self.base / "about-the-test.json"
        about.write_text(json.dumps({"kind": "experiment", "id": test["experiment_id"]}), encoding="utf-8")
        self.assertIn(f"Test {test['experiment_id']} is already registered", self.do("test.register", plan, "--target-file", str(about)))
        # The engine files the decision under the test's id, and `pages.plan` puts a colon in it, which no workspace path
        # may carry (to repair in onboarding). When it is repaired this fails, and the row "Decide a test" changes.
        self.assertIn(":", test["experiment_id"])
        self.assertIn("It stopped half way", self.do("test.decide", {"experiment_id": test["experiment_id"]}, code=4))
        self.assertEqual([], self.kept("decision"))

    def the_split_and_the_finish_stop(self, test):
        """What PARITY.md says of both rows. When the engine keeps the funnel step this fails, and the rows change."""
        name, page_key = test["experiment_id"], test["route"]["page_key"]
        start, yes = {"experiment_id": name}, self.typed_yes("split.start", test)
        self.assertIn("The split needs a connected domain first.", self.do("split.start", start, "--approval", yes, code=4))
        # Version A as `page.install` leaves it, and a domain that is connected: only a live account gives these.
        store = self.engine().store
        [destination] = store.find(S.CLIENT, "destination")
        scope = {part: destination[part] for part in S.records.SCOPE}
        for page in destination["pages"]:
            if page["page_key"] == page_key:
                page["versions"][0]["page_id"] = "page-a"
        store.put("destination", {**destination, "revision": destination["revision"] + 1})
        store.put("skill06_current", S.records.new(
            "stored_record", **scope, kind="skill06_current", record_id=f"{S.RUN}:{page_key}:A", revision=1,
            body={"funnel_id": "funnel-a", "funnel_name": "Own Your Week", "page_id": "page-a", "seo": {
                "title": "t", "description": "d", "keywords": ["k"], "author": "a", "canonical": "https://www.example.com/a"}}))

        def with_a_domain(engine):
            engine.access._domain_reader = lambda *asked: {"connected": "yes"}
            return engine
        code, said = C.do(self.data, "split.start", start, "--approval", yes, prepared=with_a_domain)
        self.assertEqual(4, code, said)
        self.assertIn("This page's own funnel step is not fully known, so nothing was changed.", said)
        self.assertIn("store what is missing: page_name, step_id.", said)

        about = ("--target-file", str(self.base / "about-the-test.json"))
        said = self.do("split.finish", {"experiment_id": name, "keep": "B"}, "--approval", self.typed_yes("split.finish", test), code=4)
        self.assertIn("Only a running test can be stopped; this test is planned.", said)
        said = self.do("finish.end", {"experiment_id": name, "cohort_cutoff": "2026-12-22T14:00:00Z"}, *about, code=4)
        self.assertIn("The test has not started yet, so there is no analysis cohort to cut off.", said)
        said = self.do("finish.promote", {"experiment_id": name, "keep": "B", "decision_id": "decision-1", "release_id": "release-1",
                                          "baseline_revision": test["baseline"]["revision"], "challenger_revision": test["challenger"]["revision"]},
                       *about, code=4)
        self.assertIn("The test has not started yet.", said)
        self.assertEqual("planned", store.get(S.CLIENT, "experiment", name)["state"])


class SharedDesignFiles(unittest.TestCase):
    def setUp(self):
        self.base = S.scratch("f57-shared-")
        self.addCleanup(shutil.rmtree, self.base, True)

    def test_a_checkout_and_an_install_each_use_their_own_copy(self):
        self.assertEqual((SHARED / "signature_launch/design").resolve(), S.ClaudeNineHost(self.base).shared_design())
        own = self.base / "skills/shared-utils/signature_launch/design"
        own.mkdir(parents=True)
        self.assertEqual(own.resolve(), S.ClaudeNineHost(self.base, skills_root=self.base / "skills").shared_design())

    def test_a_link_to_another_install_is_not_this_packs_copy(self):
        (self.base / "other/signature_launch/design").mkdir(parents=True)
        (self.base / "skills").mkdir()
        (self.base / "skills/shared-utils").symlink_to(self.base / "other")
        found = S.ClaudeNineHost(self.base, skills_root=self.base / "skills").shared_design()
        self.assertNotEqual((self.base / "other/signature_launch/design").resolve(), found)


if __name__ == "__main__":
    unittest.main()
