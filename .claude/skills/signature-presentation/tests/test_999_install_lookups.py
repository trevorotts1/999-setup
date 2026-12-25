"""Installed-layout lookups on 999: intake files, Skill 74, the 51 folder.

Builds the layout the last checker built -- helper-deps installed into an
empty config root, the bundled skills linked in beside the helpers -- then
drives the real front door. Stdlib only.

Run: python3 -I .claude/skills/signature-presentation/tests/test_999_install_lookups.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = TESTS_DIR.parent
REPO = TESTS_DIR.parents[3]
PY = sys.executable


def load_host():
    spec = importlib.util.spec_from_file_location(
        "host999_paths", str(SKILL_DIR / "host" / "999_paths.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class InstalledLayout:
    """An empty home with helpers installed and bundled skills linked in."""

    def __init__(self, tmp: str):
        self.home = Path(tmp) / "home"
        self.config = self.home / ".claude"
        self.skills = self.config / "skills"
        self.skills.mkdir(parents=True)
        for cmd in (
            [PY, "-I", str(REPO / "installer-registration/helper-deps.py"),
             "install", "--root", str(self.config)],
        ):
            r = subprocess.run(cmd, capture_output=True, text=True)
            assert r.returncode == 0, r.stdout + r.stderr
        for name in ("signature-presentation", "drama-song-ad-factory"):
            (self.skills / name).symlink_to(
                REPO / ".claude/skills" / name, target_is_directory=True)
        self.installed = self.skills / "signature-presentation"
        self.project = self.home / "project"
        self.project.mkdir()
        self.env = {**os.environ, "HOME": str(self.home),
                    "CLAUDE_CONFIG_DIR": str(self.config)}
        for k in ("KIE_LIVE_ADAPTER_PATH", "OPENCLAW_SKILLS_DIR"):
            self.env.pop(k, None)

    def door(self, *args):
        return subprocess.run(
            [PY, str(self.installed / "bin/presentation-999"),
             "--project-dir", str(self.project),
             "--owner-msg-id", "install-lookups-test", *args],
            capture_output=True, text=True, env=self.env)


class InstallLookupsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.layout = InstalledLayout(cls._tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_interview_next_prints_question_and_answer_is_taken(self):
        lay = self.layout
        r = lay.door("--interview", "--next")
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        qid = doc.get("question_id")
        self.assertTrue(qid, r.stdout[:400])
        self.assertTrue(doc.get("prompt"))
        allowed = doc.get("allowed_values") or []
        answer = allowed[0] if allowed else "test answer"
        r = lay.door("--interview", "--answer", qid, answer)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = lay.door("--interview", "--next")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotEqual(json.loads(r.stdout).get("question_id"), qid)

    def test_question_file_carries_every_row_the_driver_needs(self):
        path = (self.layout.installed / "intake/interview-app/pages"
                / "questions.json")
        self.assertTrue(path.is_file(), "driver question file missing installed")
        doc = json.loads(path.read_text(encoding="utf-8"))
        rows = doc.get("questions") or []
        self.assertTrue(rows)
        ids = [r.get("id") for r in rows]
        self.assertEqual(len(ids), len(set(ids)), "duplicate question ids")
        for row in rows:
            self.assertTrue(row.get("id"), row)
            self.assertTrue(row.get("prompt"), row.get("id"))
        by_id = {r["id"]: r for r in rows}
        self.assertIn("presentation_type", by_id)
        self.assertEqual(
            set(by_id["presentation_type"].get("allowed_values") or []),
            {"from_scratch", "content_personal", "content_general",
             "signature"})
        # The bridge files the driver and the runner load by path.
        bridge = self.layout.installed / "intake/interview-app/bridge"
        for name in ("intake_bridge.py", "intake_writer.py", "launch_ledger.py"):
            self.assertTrue((bridge / name).is_file(), name)
        fields = (self.layout.installed / "intake/interview-app/schema"
                  / "intake_fields.json")
        self.assertTrue(fields.is_file(), "intake_fields.json missing installed")

    def test_picture_helper_and_skill_folder_found_on_runner_path(self):
        lay = self.layout
        host = load_host()
        run = host.ensure_run_dir(host.default_run_dir(lay.project))
        base = {"PATH": os.environ.get("PATH", ""), "HOME": str(lay.home),
                "CLAUDE_CONFIG_DIR": str(lay.config)}
        child = host.runner_env(lay.project, run, base=base)
        adapter = child.get("KIE_LIVE_ADAPTER_PATH")
        self.assertTrue(adapter, "runner_env sets no Skill 74 path")
        self.assertTrue(Path(adapter).is_file(), adapter)
        # The old engine env must stay exactly as it was: no adapter name.
        old = host.env(lay.project, run, base=dict(base))
        self.assertNotIn("KIE_LIVE_ADAPTER_PATH", old)
        # A value the person set wins, broken included.
        runner_child = child
        child = host.runner_env(lay.project, run,
                                base={**base, "KIE_LIVE_ADAPTER_PATH": ""})
        self.assertEqual(child["KIE_LIVE_ADAPTER_PATH"], "")
        child = runner_child
        # prompt_policy (vendored bytes) finds the adapter under runner_env,
        # and the plan lane finds the 51 folder, both from the installed tree.
        code = (
            "import importlib.util, sys\n"
            f"sys.path.insert(0, {str(lay.installed / 'scripts')!r})\n"
            "spec = importlib.util.spec_from_file_location('pp', "
            f"{str(lay.installed / 'shared-utils/prompt_policy.py')!r})\n"
            "pp = importlib.util.module_from_spec(spec); spec.loader.exec_module(pp)\n"
            "print('ADAPTER', pp.find_adapter())\n"
            "from runner.lanes import plan\n"
            "print('S51', plan._s51_dir())\n"
        )
        r = subprocess.run([PY, "-I", "-c", code], capture_output=True,
                           text=True, env=child)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"ADAPTER {adapter}", r.stdout)
        self.assertIn("S51 ", r.stdout)
        self.assertNotIn("could not find the Signature checkers", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
