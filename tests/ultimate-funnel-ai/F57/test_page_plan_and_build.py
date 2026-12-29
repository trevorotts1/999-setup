"""FINALN1 part 2: the installed cli.py builds a page, plans and checks the page set, builds the one-question quiz, and
walks one planned test to its end: the split starts, the numbers come in, the decision is kept and the page is finished.

A scratch home, the real pack.py install, and every step typed as `cli.py do`, a process of its own; each yes is typed on
a pseudo-terminal. No test here writes a record. Real: the installed engine, host and store, Skill 71's write_intake.py,
assemble_page.py and build_version_b.py, the shared page assembler, the learning ledger, the quiz's tokens and Skill 6's own
check of each job, all as pack.py installed them. Played in the installed copy, because they are a browser, a second model or
the client's account: the answer of the three measured checks (a check that reads the client's brand still opens it), the
pictures render_page.py takes, the look, Skill 6's browser steps and page lists, the page a visitor gets, and the days that pass.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cli_support as C
import support as S
from test_a6_real_walk import _on_a_terminal
from ufa.adapters.skill06.blocks import visible_text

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

# The client's Convert & Flow account. It writes down each job it is asked and answers in the shape of Skill 6's own receipts:
# a split job always ends as NEEDS_VERIFICATION, because only the owner's proof run can prove a split.
ACCOUNT = '''import hashlib, json, re
from pathlib import Path
ASKED = Path(__file__).parent / "asked.jsonl"
def asked():
    return [json.loads(line) for line in ASKED.read_text().splitlines()] if ASKED.is_file() else []
def pages():
    return [one["inputs"] for one in asked() if one["operation"] in ("funnels.create", "funnels.add_page")]
def answer(operation, inputs, input_dir):
    code = (Path(input_dir) / inputs["file"]).read_text(encoding="utf-8") if "file" in inputs else None
    with ASKED.open("a") as book:
        book.write(json.dumps({"operation": operation, "inputs": inputs, "code": code}) + "\\n")
    base, status = "https://app.gohighlevel.com/v2/location/" + inputs["location_id"], "EDITOR_STEPS_COMPLETE"
    if operation == "funnels.create":
        done = [("container2", "container", {"container_url": base + "/funnels-websites/funnels/funnel-1/steps", "name": inputs["container_name"]}),
                ("page3", "page", {"editor_url": f"{base}/page-builder/page-{len(pages())}?source=funnel"})]
    elif operation == "pages.install_code":
        page = re.search("/page-builder/([A-Za-z0-9_-]+)", inputs["start_url"])[1]
        done = [(inputs["code_id"], "html", {"status": "RENDERED", "editor_url": inputs["start_url"], "preview_url": "https://www.example.com/preview/" + page,
                                             "rendered_marker": inputs["marker"], "html_sha256": hashlib.sha256(code.encode()).hexdigest(),
                                             "element_id": "el-" + inputs["code_id"], "section_id": "sec-1"}),
                ("seo2", "seo", {"status": "SEO_RENDERED", "canonical": inputs["seo"]["canonical"]})]
    elif operation == "funnels.split_variant":
        status = "NEEDS_VERIFICATION"
        done = [("native_split_variant1", "native_split_variant", {
            "editor_url": inputs["start_url"], "independent_readback": "VERIFIED", "functional_verified": False, "status": "SPLIT_VARIANT_SAVED_AND_REOPENED",
            "control_page_id": inputs["control_page_id"], "variant_page_id": inputs.get("expected_variant_id") or "page-b", "active": inputs["active"],
            "created": inputs.get("expected_variant_id") is None, "control_traffic": inputs["control_traffic"]})]
    else:
        return {"status": "STOP_UNKNOWN_OPERATION", "route": {"lane": "STOP_UNKNOWN_OPERATION"}, "reason": "this walk plays no such job"}
    results = [{"id": one, "action": action, "result": result} for one, action, result in done]
    waits = {"verification_required": [done[0][0]]} if status == "NEEDS_VERIFICATION" else {}
    return {"status": status, "route": {"lane": "playwright"}, "browser_used": True,
            "result": {"status": status, "location_id": inputs["location_id"], "results": results, **waits}}
'''
JOBS = '''from pathlib import Path
from account import answer
from recipe_cli import compile_recipe
from skill6_playwright import validate_job
def run_recipe(operation, inputs, probes, evidence_root, input_dir=None):
    validate_job(compile_recipe(operation, inputs), Path(input_dir))  # Skill 6's own check, as its host.py makes it
    return answer(operation, inputs, input_dir)
'''
PROBE = '''def run_probe():
    return {"probedAt": "2026-12-22T00:00:00Z", "platform": "mac", "blockers": [], "warnings": [], "selectedLane": "playwright_direct",
            "lanes": {"agent_browser": {"available": False}, "existing_session": {"userProfileConfigured": False},
                      "openclaw_managed_browser": {"pluginEnabled": False, "cliWorks": False, "playwrightAvailable": False, "extension": {"installed": False}},
                      "playwright_direct": {"available": True}, "cua": {"driverPresent": False}, "computer_peekaboo": {"likely": False}},
            "operationCapabilities": {"schema": "skill6-operation-capabilities/1", "transports": {"browser": {"routes": ["playwright_direct"]}}}}
'''
# Skill 6's own verifier, and so its own publish gate; only the browser session it opens and the account's side of its
# read of the saved page (the sign-in and the signed download) are played. The read and the editor shape check are its own.
SESSION = '''import contextlib
from pathlib import Path
exec(compile(Path(__file__).with_name("real_ghl_verify.py").read_text(encoding="utf-8"), "ghl_verify.py", "exec"))
_live_browser_session = contextlib.nullcontext
import io, json, re, sys, types, urllib.request
def signed_in(session, location_id, folder):
    Path(folder, "auth").mkdir()
    seed = {"indexeddb": {"entry": {"value": {"stsTokenManager": {"accessToken": "played"}}}}}
    Path(folder, "auth", "ghl-auth-seed.json").write_text(json.dumps(seed))
def evaluate(session, js, timeout=20):
    asked_for = re.search(r"/funnels/page/([\\w-]+)\\?locationId=([\\w-]+)", js)
    if not asked_for:
        return ""
    return json.dumps({"status": 200, "body": {"pageDataDownloadUrl": "https://saved.invalid/%s/%s" % asked_for.groups()}})
fetch = urllib.request.urlopen
def download(url, *more, **named):
    if not str(getattr(url, "full_url", url)).startswith("https://saved.invalid/"):
        return fetch(url, *more, **named)
    import ghl_rest_canvas
    page_id, location_id = url.split("/")[3:5]
    blob = ghl_rest_canvas.new_page_blob("<p>saved</p>", page_id=page_id, funnel_id="funnel-1", location_id=location_id)
    return io.BytesIO(json.dumps(blob).encode())
urllib.request.urlopen = download
sys.modules["ghl_form_builder"] = types.SimpleNamespace(_seed_and_land=signed_in, _eval=evaluate, _close_session=lambda location_id: None)
'''
# Skill 6's own readers of the account's two public lists, on rows this walk plays.
LISTS = '''import json
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import real_ghl_funnels_read as real
DOMAIN = Path(__file__).with_name("domain")  # there once the owner has chosen the funnel's domain
def account(request, timeout):
    from account import asked, pages
    location = parse_qs(urlsplit(request.full_url).query)["locationId"][0]
    made = [{"_id": f"page-{n}", "locationId": location, "funnelId": "funnel-1", "name": one["page_name"], "stepId": f"step-{n}"}
            for n, one in enumerate(pages(), 1)]
    copied = ["page-b"] if any(one["operation"] == "funnels.split_variant" for one in asked()) else []  # version B stands on page A's own step
    rows = {"funnels": [{"_id": "funnel-1", "name": pages()[0].get("container_name", "Own Your Week"), "locationId": location,
                         "domainId": "domain-1" if DOMAIN.is_file() else "",
                         "steps": [{"pages": [one["_id"], *(copied if one["_id"] == "page-1" else [])]} for one in made]}] if made else [],
            "count": min(len(made), 1)}
    class Answer:
        getcode = staticmethod(lambda: 200)
        read = staticmethod(lambda: json.dumps(rows if "/funnel/list" in request.full_url else {"pages": made}).encode())
    return Answer
list_funnels = real.list_funnels = partial(real.list_funnels, pit="played", opener=account)
funnel_domain = real.funnel_domain
list_pages = partial(real.list_pages, pit="played", opener=account)
'''
# The browser that reads a draft back shows exactly the code the account was given for that page; the engine's own read-back judges it.
BROWSER = '''import hashlib, shlex, sys
from pathlib import Path
from account import asked
from real_ghl_builder import strip_non_visible_html
def render_check(url, marker, run_dir, step, timeout):
    dom = "".join(one["code"] for one in asked() if one["code"] and "/page-builder/" + url.split("/preview/")[1] in one["inputs"]["start_url"])
    shown = marker in strip_non_visible_html(dom)
    said = {"ok": shown, "marker_in_rendered_dom": shown, "http": 200, "render_errors": []}
    for kind, content in (("dom", dom), ("png", "PNG"), ("console", "nothing")):  # the three files Skill 6's gate reads again
        kept = Path(run_dir) / "render" / f"served.{kind}"
        kept.write_text(content, encoding="utf-8")
        said.update({f"{kind}_path": str(kept), f"{kind}_sha256": hashlib.sha256(kept.read_bytes()).hexdigest()})
    return said
def browser_cmd(*argv):
    shot = "import sys; sys.argv[1] == 'screenshot' and open(sys.argv[2], 'wb').write(b'PNG')"
    return " ".join([shlex.join([sys.executable, "-c", shot]), *argv])
'''
SKILL6 = {"account.py": ACCOUNT, "capability_probe.py": PROBE, "ghl_verify.py": SESSION, "ghl_builder.py": BROWSER, "ghl_funnels_read.py": LISTS,
          "playwright_recipes/host.py": JOBS}
# The days that pass, and the client's public page as a visitor's browser gets it.
DAYS = '''import datetime, io, json, os, urllib.request
class Later(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return super().now(tz) + datetime.timedelta(days=int(os.environ["WALK_DAYS"]))
datetime.datetime = Later
real = urllib.request.urlopen
def visit(url, *more, **named):
    address = str(getattr(url, "full_url", url))
    if address == "https://api.leadconnectorhq.com/widget/form/frm-fixture-steady-1":  # the one form the made-up account holds
        said = io.BytesIO(json.dumps({"formPayload": {"locationId": os.environ["GOHIGHLEVEL_LOCATION_ID"]}}).encode())
        said.status = 200
        return said
    if not address.startswith("https://www.example.com/"):
        return real(url, *more, **named)
    with open(os.environ["WALK_LIVE_PAGE"], "rb") as page:
        said = io.BytesIO(page.read())
    said.status = 200
    return said
urllib.request.urlopen = visit
'''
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
        cls.tools = cls.skills / "ghl-install-pages/tools"
        for name in ("ghl_builder.py", "ghl_funnels_read.py", "ghl_verify.py"):  # the real one stays beside the played one, which uses it
            shutil.copy(cls.tools / name, cls.tools / f"real_{name}")
        for name, played in SKILL6.items():
            (cls.tools / name).write_text(played, encoding="utf-8")
        (cls.base / "clock").mkdir()
        (cls.base / "clock/sitecustomize.py").write_text(DAYS, encoding="utf-8")
        cls.fixture_class = staticmethod(design_fixture(cls.skills))

    def setUp(self):
        self.data = S.scratch("f57-pages-data-")
        self.addCleanup(shutil.rmtree, self.data, True)
        self.live = self.data / "live.html"
        self.env = {"UFA_OWNER_DATA_DIR": str(self.data), "PYTHONPATH": str(self.base / "clock"), "WALK_LIVE_PAGE": str(self.live),
                    "GOHIGHLEVEL_API_KEY": "made-up-access-value", "GOHIGHLEVEL_LOCATION_ID": S.LOCATION}
        self.pass_days(0)

    def pass_days(self, days):
        self.days = getattr(self, "days", 0) + days
        self.env["WALK_DAYS"] = str(self.days)

    def at(self, **after):
        return (datetime.now(timezone.utc) + timedelta(days=self.days, **after)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # ---- what is typed ------------------------------------------------------------------------------------------
    def cli(self, *args, code=0):
        done = subprocess.run([sys.executable, "-B", str(self.skills / "ultimate-funnel-ai/standalone/cli.py"), *args],
                              env=S.clean_env(self.home, self.env), cwd=str(self.base),
                              capture_output=True, text=True, timeout=900)
        self.assertEqual(code, done.returncode, f"{args}\n{done.stdout[-3000:]}\n{done.stderr[-3000:]}")
        return done.stdout + done.stderr

    def do(self, action, inputs, *more, code=0):
        return self.cli("do", "--client-id", S.CLIENT, "--run-id", S.RUN, "--action", action, "--inputs", json.dumps(inputs), *more, code=code)

    def say_yes(self, said):
        """The person's yes to the question in `said`, typed on a pseudo-terminal; its id."""
        code, shown = _on_a_terminal(C.yes_line(said), self.home, self.env)
        self.assertEqual(0, code, shown)
        return C.details(said)["approval_id"]

    def yes_for_the_test(self, action):
        """The person's yes for one step on the test that is walked, as it stands now."""
        test = self.experiment()
        return "--approval", self.say_yes(self.do("approval.ask", {"request": {
            "kind": "traffic_routing", "action": action, "object": {"kind": "experiment", "id": test["experiment_id"], "revision": test["revision"]},
            "plan": f"Carry out {action} for this test.", "audience": "Visitors of the page", "amount": None,
            "expires_at": "2030-01-01T00:00:00Z", "undo": "The page goes back to one version."}}))

    def owner_decides(self, action, inputs, kind):
        """What only the owner may decide: the words wait, the person types yes to them, and the same command is then done."""
        before, asked = self.kept(kind), self.do(action, inputs)
        self.assertIn("What will happen: " + C.details(asked)["plan"], asked)
        self.assertEqual(before, self.kept(kind), "nothing is saved before the yes")
        return C.details(self.do(action, inputs, "--approval", self.say_yes(asked)))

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

    def owner_confirms_offer_and_groups(self):
        self.run_dir.joinpath("profile").mkdir(parents=True, exist_ok=True)
        (self.run_dir / "profile/workforce-interview-answers.md").write_text(PROFILE, encoding="utf-8")
        self.do("offer.read_profile", {})
        for name, value in ANSWERS.items():
            after = self.owner_decides("offer.answer", {"name": name, "value": value}, "offer")
        while after["next_question"]:
            after = self.owner_decides("offer.answer", {"name": after["next_question"]["name"]}, "offer")
        self.assertTrue(after["confirmed"])
        self.do("audiences.propose", {})
        [groups] = self.kept("audience_set")
        self.owner_decides("audiences.decide", {"decisions": [{"tag": one["tag"], "decision": "keep"} for one in groups["body"]["audiences"]]}, "audience_set")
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
        words = "Save your place for the steady week."
        for tag in tags:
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

        self.name = self.kept("experiment")[0]["experiment_id"]
        self.the_split_starts()
        self.the_numbers_come_in_and_the_test_is_decided()
        self.the_page_is_finished()
        self.assertEqual("planned", self.kept("experiment")[1]["state"], "the other group's test was never touched")

    # ---- one planned test, from its split to its end ------------------------------------------------------------------
    def experiment(self):
        return next(one for one in self.kept("experiment") if one["experiment_id"] == self.name)

    def orders(self):
        return [json.loads(line) for line in (self.tools / "asked.jsonl").read_text(encoding="utf-8").splitlines()]

    def about(self):
        path = self.data / "about-the-test.json"
        path.write_text(json.dumps({"kind": "experiment", "id": self.name}), encoding="utf-8")
        return "--target-file", str(path)

    def the_split_starts(self):
        test = self.experiment()
        plan = {"page_key": test["route"]["page_key"], "baseline_revision": test["baseline"]["revision"],
                "challenger_revision": test["challenger"]["revision"], "metric": test["outcome"]["metric"],
                "min_gain_points": test["outcome"]["min_gain_points"], "outcome_window_days": test["outcome"]["window_days"],
                **test["stopping_rule"], **{name: test[name] for name in ("version_b", "baseline_rate", "spend_limit", "quality")}}
        self.assertIn(f"Test {self.name} is already registered", self.do("test.register", plan, *self.about()))
        start, page_key = {"experiment_id": self.name}, plan["page_key"]
        self.assertIn("The split needs a connected domain first.", self.do("split.start", start, *self.yes_for_the_test("split.start"), code=4))

        # version A goes into the account, and the page's own funnel step is kept as the account names it
        revisions = {one["record_id"]: one for one in self.kept("page_revision")}
        shown = [set(re.findall(r"[A-Za-z]{6,}", visible_text((self.data / "workspace" / revisions[f"{S.RUN}:{page_key}:{version}"]["body"]["paste_ready_file"])
                                                              .read_text(encoding="utf-8")))) for version in "AB"]
        keywords = sorted(set.intersection(*shown))[:3]  # Skill 6 takes three, each to be read on the page
        draft = C.details(self.do("page.install", {
            "page_key": page_key, "version": "A", "revision": plan["baseline_revision"], "funnel_id": None, "funnel_name": "Own Your Week", "page_id": None,
            "page_name": "Solo founders", "path": "/solo", "chooser_file": None,
            "seo": {"title": "Own Your Week", "description": "Own your week.", "keywords": keywords, "author": "Example Company",
                    "canonical": "https://www.example.com/solo"}}))
        self.assertEqual(("funnel-1", "page-1", False), (draft["funnel_id"], draft["page_id"], draft["published"]))
        self.assertEqual([{"step_id": "step-1", "page_name": "Solo founders"}], [one["body"] for one in self.kept("funnel_step")])

        # the person gets the clicks, publishes the page by hand in Convert & Flow, and the engine records it once it reads back live
        solo = {"page_key": page_key, "version": "A", "revision": plan["baseline_revision"], "page_id": "page-1"}
        yes = "--approval", self.say_yes(self.do("approval.ask", {"request": {
            "kind": "publish", "action": "page.publish", "object": {"kind": "page", "id": f"{S.RUN}:{page_key}:A", "revision": plan["baseline_revision"]},
            "plan": "Publish the page for solo founders.", "audience": "Solo founders", "amount": None,
            "expires_at": "2030-01-01T00:00:00Z", "undo": "The page goes back to a draft."}}))
        self.live.write_text("<html><body>Nothing is here yet.</body></html>", encoding="utf-8")
        self.assertIn("/page-builder/page-1 and click Publish at the top right", self.do("page.publish", solo, *yes, code=4))
        self.assertEqual([False], [one["body"]["published"] for one in self.kept("skill06_publish")])
        (self.tools / "domain").touch()  # the owner chooses the domain and presses Publish
        self.show_visitors("page-1")
        self.assertEqual("https://www.example.com/solo", C.details(self.do("page.publish", solo, *yes))["address"])
        [destination] = self.kept("destination")
        self.do("destination.save", {
            **{field: destination[field] for field in ("destination_id", "promise_id", "target", "approved_tags", "default_page_key")},
            "default_approval_id": None, "pages": [
                {**page, "state": "published", "versions": [{**one, "page_id": "page-1" if one["version"] == "A" else None} for one in page["versions"]]}
                if page["page_key"] == page_key else page for page in destination["pages"]]})

        started = C.details(self.do("split.start", start, *self.yes_for_the_test("split.start")))
        self.assertEqual({"A": "page-1", "B": "page-b"}, started["page_ids"])
        self.assertEqual("collecting", self.experiment()["state"])
        split = [one["inputs"] for one in self.orders() if one["operation"] == "funnels.split_variant"]
        self.assertEqual([("step-1", 100, False), ("step-1", 50, True)], [(one["step_id"], one["control_traffic"], one["active"]) for one in split])

    def show_visitors(self, page_id):
        """What Convert & Flow serves: the page's code blocks, with the builder's own markup around each."""
        codes = [one["code"] for one in self.orders() if one["operation"] == "pages.install_code" and f"/page-builder/{page_id}" in one["inputs"]["start_url"]]
        self.assertTrue(codes, page_id)
        self.live.write_text("<html><body>" + "".join(f"<div class='c-custom-code'>{code}</div>" for code in codes) + "</body></html>", encoding="utf-8")

    def the_numbers_come_in_and_the_test_is_decided(self):
        decide = {"experiment_id": self.name}
        self.pass_days(15)
        self.do("finish.end", {**decide, "cohort_cutoff": self.at(minutes=-1)}, *self.about())
        self.assertEqual("wait", C.details(self.do("test.decide", decide))["verdict"], "too early to judge")
        self.pass_days(8)
        self.assertEqual("repair", C.details(self.do("test.decide", decide))["verdict"], "no count is not a count of zero")

        def numbers(a, b):
            self.owner_decides("test.give_numbers", {**decide, "numbers": [
                {"version": "A", "visits": 1000, "sign_ups": a}, {"version": "B", "visits": 1000, "sign_ups": b}]}, "split_numbers")
            return self.do("test.decide", decide)
        # What PARITY.md says of the row: version B wins only on the quality of its sign-ups, and those are not counted here.
        said = numbers(100, 170)
        self.assertEqual("wait", C.details(said)["verdict"])
        self.assertIn("B is ahead by 7.0 points", said)
        self.assertIn("the outcome counts hold no mature records yet", said)
        self.assertEqual([], self.kept("decision"))
        self.assertEqual("keep_a", C.details(numbers(170, 100))["verdict"])
        [decision] = self.kept("decision")
        evidence = json.loads((self.data / "workspace" / decision["evidence"]).read_text(encoding="utf-8"))
        self.assertTrue(evidence["reconciliation"]["trusted"])

    def the_page_is_finished(self):
        test, [decision] = self.experiment(), self.kept("decision")
        page = f"{S.RUN}:{test['route']['page_key']}:A"
        before = [one for one in self.kept("page_revision") if one["record_id"] == page]
        inputs = {"experiment_id": self.name, "keep": "A", "decision_id": decision["decision_id"], "release_id": "release-1",
                  "baseline_revision": test["baseline"]["revision"], "challenger_revision": test["challenger"]["revision"]}
        more = (*self.yes_for_the_test("split.finish"), *self.about())
        self.assertIn("The decision says to keep version A", self.do("finish.promote", {**inputs, "keep": "B"}, *more, code=4))
        by_hand = C.details(self.do("finish.promote", inputs, *more))  # no capture of that screen is approved, so the person ends the split
        self.assertTrue(any("page-1" in step for step in by_hand["steps"]), by_hand)
        self.assertEqual("closed_to_analysis", self.experiment()["state"])
        self.do("finish.promote", {**inputs, "operator_confirmed": True}, *more)  # and the live page is then read back
        self.assertEqual("verified", self.experiment()["state"])
        self.assertEqual(["verified"], [one["state"] for one in self.kept("release")])
        self.assertEqual(before, [one for one in self.kept("page_revision") if one["record_id"] == page], "version A stays the page")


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
