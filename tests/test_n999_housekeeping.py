#!/usr/bin/env python3
"""Housekeeping checks for the four 999 items in Trevor SUP-1796396048(h).

Fable review line 92 / master line 225 name four 999 items; Astra's change
register names the files (CHG-0127, CHG-0128, CHG-0129, CHG-0132, RISK-0011):

  bundle manifest 23 versus 22   -> CONTROL/bundled-components.json
  Skill 85 registration          -> 85-android-sms-system/registration.json
  sync-nine-skills.sh migration  -> scripts/sync-nine-skills.sh --migrate
  release pinning                -> CONTROL/release-pin.json + checker

UltimateFunnelRegistration checks the ultimate-funnel-ai registration (F58): the
registry, the component record and the count text, the paired skill's helper
closure, the install plan from a scratch home, and the workflow that runs
tests/ultimate-funnel-ai. The release pin and the digests are the integrator's
and stay on the 23 earlier skills until that fold-in.

Run: python3 -I tests/test_n999_housekeeping.py
"""
import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as handle:
        return json.load(handle)


def registry_names():
    path = os.path.join(ROOT, "CONTROL", "bundled-skills.txt")
    with open(path, encoding="utf-8") as handle:
        return [
            line.strip()
            for line in handle
            if line.strip() and not line.strip().startswith("#")
        ]


class BundleManifest(unittest.TestCase):
    def test_registry_and_components_agree_on_25(self):
        names = registry_names()
        comps = load("CONTROL/bundled-components.json")
        self.assertEqual(len(names), 25, "the bundled registry is 25 entries")
        self.assertEqual(len(comps["components"]), len(names),
                         "component records must equal the registry count")
        self.assertEqual(set(comps["components"]), set(names),
                         "component records and registry names must match")
        self.assertIn("(25;", comps["generatedBy"])


class Skill85Registration(unittest.TestCase):
    def test_explicit_repo_only_registration(self):
        reg = load("85-android-sms-system/registration.json")
        self.assertEqual(reg["schema"], "blackceo.skill.registration/1")
        self.assertEqual(reg["skill"]["name"], "android-sms-system")
        self.assertEqual(reg["skill"]["number"], "85")
        self.assertEqual(reg["registration"]["bundle_status"], "not-bundled")
        self.assertEqual(reg["registration"]["distribution"], "repo-tree only")
        self.assertNotIn("android-sms-system", registry_names())
        self.assertNotIn("85-android-sms-system", registry_names())
        # The vendored department map is byte-identical to onboarding main
        # (re-vendored by scripts/pins-follow.py --bump); onboarding now lists
        # skill 85 in it. Listing in the map is not bundling: the registry
        # assertions above keep 85 out of CONTROL/bundled-skills.txt.
        mapping = load("23-ai-workforce-blueprint/skill-department-map.json")
        numbers = [row.get("skill") for row in mapping["skills"]]
        slugs = [row.get("slug") for row in mapping["skills"]]
        self.assertIn("85", numbers)
        self.assertIn("android-sms-system", slugs)


class SyncMigrationPath(unittest.TestCase):
    def test_migrate_flag_is_documented(self):
        out = subprocess.run(
            ["bash", os.path.join(ROOT, "scripts", "sync-nine-skills.sh"), "--help"],
            capture_output=True, text=True, check=True,
        ).stdout
        self.assertIn("--migrate", out)
        self.assertIn("backup", out)


class ReleasePinning(unittest.TestCase):
    """F57 adds the 25th entry (48-facebook-ad-generator). The pin is the integrator's: until the fold-in
    mints it, it still holds the 24 earlier skills, and this class says so instead of failing on it."""

    def minted(self, pin, names):
        return pin["skill_count"] == len(names)

    def test_pin_matches_registry_and_digests(self):
        pin = load("CONTROL/release-pin.json")
        names = registry_names()
        self.assertEqual(pin["schema"], "blackceo.n999.release-pin/1")
        self.assertRegex(pin["tested_commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(pin["skill_count"], 25 if self.minted(pin, names) else 24)
        self.assertEqual(list(pin["skills"].keys()), names if self.minted(pin, names) else names[:-1])
        self.assertEqual(pin["pin_env"], "NINE_SETUP_REF")

    def test_channel_references_the_pin(self):
        comps = load("CONTROL/bundled-components.json")
        self.assertEqual(comps["channel"]["testedPin"], "CONTROL/release-pin.json")
        self.assertEqual(comps["channel"]["installPolicy"],
                         "install from the tested pin only; never from moving main")

    def test_checker_passes(self):
        result = subprocess.run(
            [sys.executable, "-I", os.path.join(ROOT, "scripts", "check-release-pin.py"), "--check"],
            capture_output=True, text=True,
        )
        pin, names = load("CONTROL/release-pin.json"), registry_names()
        if self.minted(pin, names):
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS", result.stdout)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("48-facebook-ad-generator", result.stdout + result.stderr,
                          "the one entry awaiting the integrator's mint")


UFA_SKILL = "ultimate-funnel-ai"
UFA_REL = ".claude/skills/ultimate-funnel-ai"
UFA_WORKFLOW = ".github/workflows/ultimate-funnel-tests.yml"
ADAPTER_REL = "installer-registration/bundle_adapter.py"
NO_SCREEN_MODULES = {"tkinter", "webbrowser", "playwright", "selenium",
                     "pyautogui", "PIL", "customtkinter", "appscript"}
_LIVE_PLAN = {}


def _adapter():
    path = os.path.join(ROOT, ADAPTER_REL)
    if "f58_bundle_adapter" not in sys.modules:
        spec = importlib.util.spec_from_file_location("f58_bundle_adapter", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module  # bundle_adapter uses @dataclass
        spec.loader.exec_module(module)
    return sys.modules["f58_bundle_adapter"]


def _copy_skill(dest):
    shutil.copytree(os.path.join(ROOT, UFA_REL), dest,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    with open(os.path.join(dest, "VERSION"), "w", encoding="utf-8") as handle:
        handle.write("1.0.0\n")


def _fixture_bundle(base):
    """A one-skill bundle under `base`: the real paired skill files plus a VERSION."""
    root = os.path.join(base, "bundle")
    os.makedirs(os.path.join(root, "CONTROL"))
    with open(os.path.join(root, "CONTROL", "bundled-skills.txt"), "w", encoding="utf-8") as handle:
        handle.write("# fixture\n%s\n" % UFA_SKILL)
    comps = {"schema": "bundled-components@1",
             "components": {UFA_SKILL: [{"version": "1.0.0", "repoPath": UFA_REL}]}}
    with open(os.path.join(root, "CONTROL", "bundled-components.json"), "w", encoding="utf-8") as handle:
        json.dump(comps, handle)
    _copy_skill(os.path.join(root, UFA_REL))
    return root


def _fixture_copy(src, dest, version, extra=False):
    shutil.copytree(src, dest)
    with open(os.path.join(dest, "VERSION"), "w", encoding="utf-8") as handle:
        handle.write(version + "\n")
    if extra:
        with open(os.path.join(dest, "custom-notes.md"), "w", encoding="utf-8") as handle:
            handle.write("custom edit kept by the operator\n")


def _live_install_plan():
    """The real bundle adapter, run headless from a scratch home: list and plan."""
    if not _LIVE_PLAN:
        with tempfile.TemporaryDirectory(prefix="f58-plan-") as base:
            home = os.path.join(base, "home")
            os.makedirs(home)
            workdir = os.path.join(base, "elsewhere")
            os.makedirs(workdir)
            env = {k: v for k, v in os.environ.items()
                   if k not in ("CLAUDE_CONFIG_DIR", "DISPLAY")}
            env["HOME"] = home
            adapter = os.path.join(ROOT, ADAPTER_REL)
            listed = subprocess.run(
                [sys.executable, "-I", "-B", adapter, "--root", ROOT, "--list-skills"],
                cwd=workdir, env=env, capture_output=True, text=True, timeout=180)
            planned = subprocess.run(
                [sys.executable, "-I", "-B", adapter, "--root", ROOT,
                 "--install-plan", "--home", home, "--claude-root", os.path.join(home, ".claude")],
                cwd=workdir, env=env, capture_output=True, text=True, timeout=180)
            rows = {}
            for line in planned.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) == 6:
                    rows[parts[1]] = parts
            _LIVE_PLAN.update({
                "home": home,
                "list_rc": listed.returncode, "listed": listed.stdout.splitlines(),
                "plan_rc": planned.returncode,
                "plan_err": planned.stderr, "rows": rows,
            })
    return _LIVE_PLAN


class UltimateFunnelRegistration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="f58-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a1_both_config_roots_resolve_under_the_scratch_home(self):
        ba = _adapter()
        home = os.path.join(self.tmp, "scratch-home")
        os.makedirs(home)
        root, skills, name, source = ba.resolve_harness_root(home)
        self.assertEqual((str(root), str(skills), name, source),
                         (os.path.join(home, ".claude"), os.path.join(home, ".claude", "skills"),
                          "claude", "default"))
        root9, skills9, name9, _ = ba.resolve_harness_root(home, harness="claude-nine")
        self.assertEqual((str(root9), str(skills9), name9),
                         (os.path.join(home, ".claude-nine"),
                          os.path.join(home, ".claude-nine", "skills"), "claude-nine"))
        self.assertEqual([n for n, _ in ba.HARNESS_ROOTS if n in ba.INSTALL_HARNESSES],
                         ["claude", "claude-nine"])
        explicit, _s, _n, source = ba.resolve_harness_root(home, claude_root=os.path.join(home, "chosen"))
        self.assertEqual((str(explicit), source), (os.path.join(home, "chosen"), "--claude-root"))
        for resolved in (root, root9):
            self.assertEqual(os.path.dirname(resolved), home,
                             "the plan never leaves the scratch home")
            self.assertNotEqual(resolved, os.path.expanduser("~/.claude"))
        bundle = ba.load_bundle(_fixture_bundle(self.tmp))
        for harness in ("claude", "claude-nine"):
            target_root = ba.resolve_harness_root(home, harness=harness)[0]
            row = ba.install_plan(bundle, target_root, home)[0]
            self.assertEqual(row[0], "link")
            self.assertEqual(row[3], os.path.join(target_root, "skills", UFA_SKILL))

    def test_a1_mac_and_windows_path_handling(self):
        ba = _adapter()
        self.assertEqual(ba.parse_registry_text("# header\r\n%s # inline note\r\n\r\n" % UFA_SKILL),
                         [UFA_SKILL], "a CRLF registry with an inline comment parses like LF")
        text = b"# mixed line endings\r\nline one   \r\nline two\t\n\n"
        self.assertEqual(ba.canonical_bytes(text), ba.canonical_bytes(text.replace(b"\r\n", b"\n")),
                         "a Windows CRLF checkout hashes like the LF tree")
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        real = os.path.join(self.tmp, "real")
        os.makedirs(real)
        link = os.path.join(self.tmp, "link")
        os.symlink(real, link)
        from pathlib import Path
        self.assertTrue(ba._is_link(Path(link)), "a POSIX symlink is a link")
        self.assertFalse(ba._is_link(Path(plain)), "a real directory is not a link")

        class Junction:
            def is_symlink(self):
                return False

            def is_junction(self):
                return True
        self.assertTrue(ba._is_link(Junction()), "a Windows junction counts as a link when reported")
        skill = os.path.join(self.tmp, "stamp")
        os.makedirs(skill)
        with open(os.path.join(skill, "skill-version.txt"), "w", encoding="utf-8") as handle:
            handle.write("1.0.0\n")
        self.assertEqual(ba.read_skill_version(Path(skill))[0], "1.0.0",
                         "skill-version.txt is read when VERSION is absent")
        for rel in (ADAPTER_REL, UFA_REL + "/paired/paired_adapter.py"):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as handle:
                source = handle.read()
            for token in ("sys.platform", "platform.system", "os.name", "winreg", "DISPLAY",
                          "webbrowser", "tkinter", "osascript"):
                self.assertNotIn(token, source, "%s must not branch on the host OS or a screen" % rel)

    def test_a1_stale_real_copy_is_preserved_and_stale_link_is_relinked(self):
        ba = _adapter()
        root = _fixture_bundle(self.tmp)
        src = os.path.join(root, UFA_REL)
        bundle = ba.load_bundle(root)
        home = os.path.join(self.tmp, "home")
        target_root = os.path.join(home, ".claude")
        target = os.path.join(target_root, "skills", UFA_SKILL)

        def plan():
            return ba.install_plan(bundle, target_root, home)[0]

        self.assertEqual(plan()[0], "link", "fresh install links the shipped tree")
        os.makedirs(os.path.dirname(target))
        os.symlink(src, target)
        self.assertEqual(plan()[0], "up-to-date", "a link at the source is left alone")
        os.unlink(target)

        old = os.path.join(self.tmp, "old-0.9.0")
        _fixture_copy(src, old, "0.9.0", extra=True)
        os.symlink(old, target)
        row = plan()
        self.assertEqual(row[0], "relink", "a link to an older tree is repointed")
        self.assertIn("only the link is repointed", row[5])
        self.assertTrue(os.path.isfile(os.path.join(old, "custom-notes.md")),
                        "the old target is left untouched")
        os.unlink(target)

        os.symlink(os.path.join(self.tmp, "gone"), target)
        self.assertEqual(plan()[0], "relink", "a broken link is repointed")
        os.unlink(target)

        _fixture_copy(src, target, "0.9.0", extra=True)
        before = ba.tree_digest(target)
        row = plan()
        self.assertEqual(row[0], "preserve", "a stale REAL copy is never replaced")
        self.assertIn("real directory is never replaced", row[5])
        self.assertIn("shipped 1.0.0 newer than installed 0.9.0", row[5])
        self.assertEqual(before, ba.tree_digest(target), "the plan wrote nothing into the real copy")
        self.assertTrue(os.path.isfile(os.path.join(target, "custom-notes.md")))
        self.assertFalse(os.path.exists(os.path.join(home, ".claude-skill-backups")),
                         "no backup is minted without explicit consent")
        self.assertEqual(ba.decide(bundle.by_name(UFA_SKILL), "0.9.0").action, "update",
                         "the update decision says update; only the real-copy rule preserves")

        shutil.rmtree(target)
        _fixture_copy(src, target, "9.9.9", extra=True)
        row = plan()
        self.assertEqual(row[0], "preserve")
        self.assertIn("refusing downgrade", row[5])
        shutil.rmtree(target)
        _fixture_copy(src, target, "not-a-version")
        self.assertEqual(plan()[0], "preserve", "an unreadable stamp is never overwritten")

        live = _live_install_plan()
        self.assertEqual(live["plan_rc"], 0, live["plan_err"])
        fresh = live["rows"].get(UFA_SKILL)
        self.assertIsNotNone(fresh, "the real plan carries ultimate-funnel-ai:\n%s" % live["plan_err"])
        self.assertEqual(fresh[0], "link", "from an empty scratch home the real plan links it")
        self.assertEqual(fresh[2], os.path.join(ROOT, UFA_REL))

    def test_a1_missing_helpers_and_prerequisites_are_disclosed(self):
        manifest = load("installer-registration/helper-dependencies.json")
        closures = [c for c in manifest.get("skillClosures", []) if c.get("skill") == UFA_SKILL]
        self.assertEqual(len(closures), 1, "one closure record for ultimate-funnel-ai")
        closure = closures[0]
        paired = closure["paired"]
        self.assertTrue(paired["registered"])
        self.assertEqual(paired["helpers"], [], "paired mode needs no helper skill")
        self.assertEqual(paired["localImports"], [], "paired mode imports no engine file")
        self.assertEqual(paired["platforms"], ["macos", "linux", "windows"])
        self.assertFalse(paired["needsScreen"])
        self.assertTrue(os.path.isfile(os.path.join(ROOT, paired["entryPoint"])))
        for rel in paired["files"]:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, UFA_REL, rel)), rel)
        prereq = {row["name"]: row for row in paired["externalPrerequisites"]}
        self.assertIn("paired campaign service", prereq)
        self.assertIn("UFA_PAIRED_ENGINE_TOKEN", prereq)
        self.assertEqual(prereq["paired campaign service"]["version"], "1.0.0")
        standalone = closure["standalone"]
        self.assertTrue(standalone["registered"], "F57 registers standalone mode")
        self.assertEqual([], standalone["helpersMissing"])
        for name in ("48-facebook-ad-generator", "45-design-intelligence-library", "66-kie-image", "74-kie-live-adapter"):
            self.assertIn(name, standalone["helpersVendored"])
        self.assertEqual({"N01", "N02", "N03"}, set(standalone["pieces"]))
        for piece in standalone["pieces"].values():
            self.assertTrue(os.path.isfile(os.path.join(ROOT, piece["path"])), piece["path"])
        self.assertTrue(os.path.isdir(os.path.join(ROOT, ".claude", "skills", "48-facebook-ad-generator")))
        self.assertTrue(os.path.isdir(os.path.join(ROOT, ".claude", "skills", "ultimate-funnel-ai", "standalone", "helpers", "45-design-intelligence-library")))
        self.assertTrue(os.path.isfile(os.path.join(ROOT, UFA_REL, "standalone", "pack-manifest.json")))
        self.assertNotIn(UFA_SKILL, [h["name"] for h in manifest["helpers"]],
                         "the pinned helper list is unchanged")
        for key in ("upgrade", "rollback", "ownershipTransfer"):
            self.assertTrue(closure["lifecycle"][key].strip())
        text = json.dumps(closure).lower()
        for token in (".openclaw", "openclaw/", "/users/", "/volumes/", "~/"):
            self.assertNotIn(token, text)
        with open(os.path.join(ROOT, UFA_REL, "SKILL.md"), encoding="utf-8") as handle:
            page = handle.read().lower()
        for token in (".openclaw", "openclaw/", "/users/", "/volumes/", "~/"):
            self.assertNotIn(token, page)

    def test_a1_command_and_result_semantics_are_unchanged(self):
        folder = os.path.join(ROOT, "tests", "ultimate-funnel-ai", "F56")
        self.assertTrue(os.path.isfile(os.path.join(folder, "test_f56_paired_adapter.py")))
        empty_home = os.path.join(self.tmp, "empty-home")
        os.makedirs(empty_home)
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "DISPLAY")}
        env["HOME"] = empty_home
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-m", "unittest", "discover", "-s",
             os.path.join("tests", "ultimate-funnel-ai", "F56"), "-p", "test_*.py"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stderr[-3000:])
        match = re.search(r"Ran (\d+) tests?", proc.stderr)
        self.assertTrue(match, proc.stderr[-500:])
        self.assertGreaterEqual(int(match.group(1)), 18)
        self.assertIn("OK", proc.stderr.splitlines()[-1])
        registration = load(UFA_REL + "/paired/registration.json")
        schema = load(UFA_REL + "/paired/command_schema.json")
        self.assertEqual(schema["protocol"], "ufa-paired/1")
        self.assertEqual(schema["origin_door"], "claude-nine")
        self.assertEqual(registration["skill"]["version"], schema["pinned_service_version"])
        with open(os.path.join(ROOT, UFA_REL, "SKILL.md"), encoding="utf-8") as handle:
            front = handle.read().split("---\n", 2)[1]
        self.assertIn('version: "%s"' % schema["pinned_service_version"], front)

    def test_a2_record_count_text_and_housekeeping_agree(self):
        names = registry_names()
        comps = load("CONTROL/bundled-components.json")
        self.assertEqual(len(names), 25)
        self.assertEqual(names[-2], UFA_SKILL)
        self.assertEqual(names[-1], "48-facebook-ad-generator")
        self.assertEqual(list(comps["components"]), names)
        record = comps["components"][UFA_SKILL]
        self.assertEqual(len(record), 1)
        row = record[0]
        self.assertEqual(row["version"], "1.0.0")
        self.assertEqual(row["platform"], "any")
        self.assertEqual(row["installFrom"], "repo-tree")
        self.assertEqual(row["repoPath"], UFA_REL)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, row["repoPath"], "SKILL.md")))
        self.assertIn("(25;", comps["generatedBy"])
        self.assertNotIn("(24;", comps["generatedBy"])
        with open(os.path.abspath(__file__), encoding="utf-8") as handle:
            own = handle.read()
        # The three carried counts the spec names, in the housekeeping classes above this one:
        # the registry count, the count text of bundled-components.json, the release pin.
        head = own.split("class UltimateFunnelRegistration")[0]
        self.assertEqual(head.count("len(names), 25"), 1)
        self.assertEqual(head.count('assertIn("(25;", comps["generatedBy"])'), 1)
        self.assertEqual(head.count('pin["skill_count"], 25'), 1)
        for stale in ("len(names), 24", 'assertIn("(24;"', '["skill_count"], 24)', "len(names), 23", 'assertIn("(23;"', '["skill_count"], 23)'):
            self.assertNotIn(stale, head)
        BundleManifest("test_registry_and_components_agree_on_25").test_registry_and_components_agree_on_25()

    def test_a2_digests_and_release_pin_are_untouched(self):
        names = registry_names()
        earlier = names[:-1]
        digests = load("CONTROL/bundle-digests.json")
        pin = load("CONTROL/release-pin.json")
        minted = set(digests["skills"]) == set(names)
        self.assertIn(set(digests["skills"]), (set(earlier), set(names)),
                      "bundle-digests.json is the integrator's: the 23 earlier skills "
                      "before the fold-in, or all 24 after the integrator's mint")
        self.assertEqual(digests["distribution_order"]["order"],
                         names if minted else earlier)
        self.assertEqual(pin["skill_count"], 25 if minted else 24)
        self.assertEqual(list(pin["skills"]), names if minted else earlier)
        self.assertRegex(pin["tested_commit"], r"^[0-9a-f]{40}$")
        for name, row in pin["skills"].items():
            self.assertEqual(row["digest"], "sha256:" + digests["skills"][name]["digest"], name)

    def test_a2_workflow_runs_every_ultimate_funnel_test_folder(self):
        path = os.path.join(ROOT, UFA_WORKFLOW)
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("\t", text, "the workflow is YAML: no tab characters")
        self.assertIn("name: ultimate-funnel-tests", text)
        self.assertIn("runs-on: ubuntu-latest", text)
        self.assertGreaterEqual(text.count("- '.github/workflows/ultimate-funnel-tests.yml'"), 2)
        self.assertIn("tests/ultimate-funnel-ai/**", text)
        self.assertIn("pull_request:", text)
        self.assertIn("draft == false", text)
        self.assertIn("tests/ultimate-funnel-ai/*/", text)
        self.assertIn("python3 -I -B -m unittest discover", text)
        self.assertIn("-p 'test_*.py'", text)
        self.assertIn('HOME="$RUNNER_TEMP/empty-home"', text)
        base = os.path.join(ROOT, "tests", "ultimate-funnel-ai")
        folders = sorted(d for d in os.listdir(base)
                         if os.path.isdir(os.path.join(base, d)))
        self.assertIn("F56", folders)
        for folder in folders:
            tests = [f for f in os.listdir(os.path.join(base, folder)) if f.startswith("test_") and f.endswith(".py")]
            self.assertTrue(tests, "%s needs a test_*.py or unittest fails an empty folder" % folder)

    def test_shared_kie_counter_finds_its_pace_beside_the_vendored_helpers(self):
        """Skill 75 runs the vendored Skill 74, whose counter reads the pace from the folder beside shared-utils."""
        helpers = os.path.join(ROOT, "installer-registration", "helpers")
        pace = os.path.join("references", "speed-limits.json")
        with open(os.path.join(ROOT, ".claude", "skills", "drama-song-ad-factory", pace), "rb") as handle:
            wanted = handle.read()
        code = "import sys; sys.path.insert(0, sys.argv[1]); import kie_counter; print(kie_counter.pace())"
        env = {k: v for k, v in os.environ.items() if k != "OPENCLAW_SKILLS_DIR"}
        env.update(HOME=self.tmp, USERPROFILE=self.tmp)
        got = subprocess.run([sys.executable, "-B", "-c", code, os.path.join(helpers, "shared-utils")],
                             env=env, capture_output=True, text=True)
        self.assertEqual(got.returncode, 0, got.stderr)
        rule = json.loads(wanted)["pacing"]
        self.assertEqual(got.stdout.strip(), str((rule["requests_per_window"], rule["window_seconds"])))
        with open(os.path.join(helpers, "75-drama-song-ad-factory", pace), "rb") as handle:
            self.assertEqual(handle.read(), wanted, "copy the Skill 75 pace file here again")

    def test_a3_linux_server_box_scratch_home_no_screen(self):
        ba = _adapter()
        root = _fixture_bundle(self.tmp)
        bundle = ba.load_bundle(root)
        for label in ("mac-home", "linux-server-home"):
            home = os.path.join(self.tmp, label)
            os.makedirs(home)
            resolved, skills, name, _ = ba.resolve_harness_root(home)
            self.assertEqual((str(resolved), str(skills), name),
                             (os.path.join(home, ".claude"), os.path.join(home, ".claude", "skills"), "claude"))
            row = ba.install_plan(bundle, resolved, home)[0]
            self.assertEqual(row[:2] + (row[3],), ("link", UFA_SKILL, os.path.join(str(resolved), "skills", UFA_SKILL)))
        live = _live_install_plan()
        self.assertEqual(live["list_rc"], 0)
        self.assertEqual(live["listed"][-1], "48-facebook-ad-generator")
        self.assertIn(UFA_SKILL, live["listed"])
        row = live["rows"][UFA_SKILL]
        self.assertEqual(row[0], "link")
        self.assertTrue(row[3].startswith(os.path.join(live["home"], ".claude", "skills")),
                        "the planned target sits in the scratch home, never a real config root")
        self.assertRegex(row[4], r"^[0-9a-f]{64}$")
        adapter_path = os.path.join(ROOT, UFA_REL, "paired", "paired_adapter.py")
        with open(adapter_path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module.split(".")[0])
        self.assertFalse(modules & NO_SCREEN_MODULES, "no step of the paired adapter needs a screen")
        self.assertFalse(any(m in modules for m in ("subprocess", "http.server", "ctypes")), sorted(modules))
        with open(adapter_path, encoding="utf-8") as handle:
            self.assertNotIn("DISPLAY", handle.read())
        closure = [c for c in load("installer-registration/helper-dependencies.json")["skillClosures"]
                   if c["skill"] == UFA_SKILL][0]
        self.assertFalse(closure["paired"]["needsScreen"])
        self.assertIn("linux", closure["paired"]["platforms"])


class SafeHttp(unittest.TestCase):
    def test_a_key_follows_no_redirect(self):
        got = subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "tests", "test_safe_http.py")],
                             capture_output=True, text=True)
        self.assertEqual(got.returncode, 0, got.stderr)


class StandaloneRegistration(unittest.TestCase):
    """F57: the standalone pack is registered in the same three files and the count moved with it."""

    def test_a7_standalone_entries_are_in_all_three_registration_files(self):
        names = registry_names()
        self.assertEqual(25, len(names))
        self.assertEqual("48-facebook-ad-generator", names[-1])
        with open(os.path.join(ROOT, "CONTROL", "bundled-skills.txt"), encoding="utf-8") as handle:
            raw = handle.read()
        comps = load("CONTROL/bundled-components.json")
        closure = [c for c in load("installer-registration/helper-dependencies.json")["skillClosures"]
                   if c["skill"] == UFA_SKILL][0]["standalone"]
        self.assertTrue(closure["registered"])
        self.assertEqual({"N01", "N02", "N03"}, set(closure["pieces"]))
        self.assertEqual({"N01", "N02", "N03"}, set(comps["components"][UFA_SKILL][0]["standalone"]["pieces"]))
        for piece in ("N01", "N02", "N03"):
            self.assertIn(piece, raw)
        for path in (closure["entryPoint"], closure["installer"], closure["pack"]):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, path)), path)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, closure["pieces"]["N01"]["path"])))
        self.assertIn("48-facebook-ad-generator", comps["components"])
        self.assertEqual(1, len(comps["components"]["48-facebook-ad-generator"]))
        self.assertNotIn("(24;", comps["generatedBy"])

    def test_a7_the_pack_manifest_is_one_listing_with_digests(self):
        manifest = load(os.path.join(UFA_REL, "standalone", "pack-manifest.json"))
        self.assertEqual("blackceo.ultimate-funnel-pack/1", manifest["schema"])
        self.assertTrue(all(isinstance(v, str) and len(v) == 64 for v in manifest["files"].values()))
        self.assertNotIn("openclaw", json.dumps(manifest).lower())
        self.assertTrue(os.path.isdir(os.path.join(ROOT, "tests", "ultimate-funnel-ai", "F57")))


class HelperPins(unittest.TestCase):
    def test_every_vendored_helper_equals_its_pin(self):
        spec = importlib.util.spec_from_file_location(
            "helper_deps", os.path.join(ROOT, "installer-registration", "helper-deps.py"))
        deps = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(deps)
        helpers = load("installer-registration/helper-dependencies.json")["helpers"]
        self.assertEqual({row[1] for row in deps.HELPER_SPECS}, {h["name"] for h in helpers})
        for helper in helpers:
            with self.subTest(helper=helper["name"]):
                folder = os.path.join(ROOT, "installer-registration", "helpers", helper["name"])
                self.assertEqual(helper["treeSha256"], deps.tree_hash(folder),
                                 "run installer-registration/helper-deps.py repin and commit the manifest")


if __name__ == "__main__":
    unittest.main(verbosity=2)
