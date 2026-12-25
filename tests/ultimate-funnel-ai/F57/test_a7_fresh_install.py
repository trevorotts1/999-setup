"""F57-A7: the caf helper (N01), the yes and view commands (N02) and the schedule (N03) are registered, and a fresh
install into a scratch home with no OpenClaw folder gives a working caf, "show my campaign" and the yes command."""
import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import unittest
import time
from pathlib import Path
from unittest import mock

import support as S

NO_KEY = "ERROR: GOHIGHLEVEL_API_KEY is not set"
# The system folders only: a caf, node or python this machine has must not decide the result. The child is started
# with sys.executable, so it needs no python3 by name from elsewhere, and nothing here runs node.
SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")


def child_env(home, env_more=None):
    """The child's settings: the bare PATH, with the scratch home's own commands first."""
    return S.clean_env(home, {"PATH": os.pathsep.join([f"{home}/.local/bin", *SYSTEM_PATH]), **(env_more or {})})


def run(argv, *, home, env_more=None, stdin=None, timeout=300, cwd=None):
    env = child_env(home, env_more)
    return subprocess.run(argv, env=env, cwd=str(cwd or S.ROOT), input=stdin, capture_output=True, text=True, timeout=timeout)


class RegistrationFiles(unittest.TestCase):
    def test_a7_the_three_registration_files_and_the_count_carry_n01_n02_n03(self):
        names = [line.strip() for line in (S.ROOT / "CONTROL/bundled-skills.txt").read_text().splitlines()
                 if line.strip() and not line.strip().startswith("#")]
        raw = (S.ROOT / "CONTROL/bundled-skills.txt").read_text()
        self.assertEqual(25, len(names))
        self.assertEqual("48-facebook-ad-generator", names[-1])
        self.assertEqual("ultimate-funnel-ai", names[-2])
        for piece in ("N01", "N02", "N03"):
            self.assertIn(piece, raw)
        comps = json.loads((S.ROOT / "CONTROL/bundled-components.json").read_text())
        self.assertEqual(25, len(comps["components"]))
        self.assertIn("(25;", comps["generatedBy"])
        self.assertEqual(list(comps["components"]), names)
        self.assertEqual("v2.0.19", comps["components"]["48-facebook-ad-generator"][0]["version"])
        pieces = comps["components"]["ultimate-funnel-ai"][0]["standalone"]["pieces"]
        self.assertEqual({"N01", "N02", "N03"}, set(pieces))
        for piece in pieces.values():
            self.assertTrue((S.ROOT / piece["path"]).is_file(), piece["path"])
        h = json.loads((S.ROOT / "installer-registration/helper-dependencies.json").read_text())
        closure = [c for c in h["skillClosures"] if c["skill"] == "ultimate-funnel-ai"][0]["standalone"]
        self.assertTrue(closure["registered"])
        self.assertEqual({"N01", "N02", "N03"}, set(closure["pieces"]))
        self.assertEqual([], closure["helpersMissing"])
        for rel in ("48-facebook-ad-generator", "45-design-intelligence-library", "66-kie-image", "74-kie-live-adapter"):
            self.assertIn(rel, closure["helpersVendored"])
        self.assertTrue((S.ROOT / ".claude/skills/48-facebook-ad-generator").is_dir())
        self.assertTrue((S.ROOT / ".claude/skills/ultimate-funnel-ai/standalone/helpers/45-design-intelligence-library").is_dir())
        for rel in closure["files"]:
            self.assertTrue((S.SKILL / rel).is_file(), rel)
        text = json.dumps(closure).lower()
        for token in (".openclaw", "openclaw/", "/users/", "/volumes/", "~/"):
            self.assertNotIn(token, text)
        self.assertTrue((S.ROOT / "tests/ultimate-funnel-ai/F57/test_a7_fresh_install.py").is_file())
        self.assertEqual(25, json.loads((S.ROOT / "CONTROL/bundled-components.json").read_text())["components"].__len__())


class FreshInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = S.scratch("f57-install-")
        cls.home, cls.root, cls.data = cls.base / "home", cls.base / "claude-nine", cls.base / "data"
        cls.home.mkdir(); cls.root.mkdir(); cls.data.mkdir()
        machine = cls.base / "machine"  # a working caf this machine already has: it must change nothing
        machine.mkdir()
        (machine / "caf").write_text("#!/bin/sh\nexit 0\n")
        (machine / "caf").chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{machine}{os.pathsep}{os.environ.get('PATH', '')}"}):
            cls.install = run([sys.executable, "-I", "-B", str(S.STANDALONE / "pack.py"), "install",
                               "--home", str(cls.home), "--config-root", str(cls.root)], home=cls.home, cwd=cls.base)
        cls.skill = cls.root / "skills" / "ultimate-funnel-ai"
        cls.cli = cls.skill / "standalone" / "cli.py"
        cls.env = {"UFA_OWNER_DATA_DIR": str(cls.data)}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, True)

    def test_a7_fresh_install_into_a_scratch_home_with_no_openclaw_folder(self):
        self.assertEqual(0, self.install.returncode, self.install.stderr[-3000:])
        self.assertFalse((self.home / ".openclaw").exists())
        self.assertFalse((self.root / "openclaw").exists())
        self.assertTrue((self.skill / "standalone" / "engine" / "86-ultimate-funnel-ai" / "ufa").is_dir())
        self.assertTrue((self.root / "skills" / "48-facebook-ad-generator" / "SKILL.md").is_file())
        self.assertTrue((self.skill / "standalone" / "helpers" / "45-design-intelligence-library" / "scripts" / "diu_validator.py").is_file())
        self.assertTrue((self.root / "skills" / "ghl-install-pages").is_dir())
        self.assertTrue((self.root / "skills" / "convert-and-flow-operator" / "tools" / "engine" / "caf").is_file())

    def test_a7_caf_works(self):
        self.assertEqual(0, self.install.returncode, self.install.stderr[-2000:])
        caf = self.home / ".local" / "bin" / "caf"
        self.assertTrue(caf.is_file() and os.access(caf, os.X_OK))
        target = (self.root / "skills" / "convert-and-flow-operator" / "tools" / "engine" / "caf").resolve()
        self.assertIn(str(target), caf.read_text(), "caf points at 999's own copy of Skill 44")
        done = run([str(caf)], home=self.home)
        self.assertIn(NO_KEY, done.stdout + done.stderr, "caf starts 999's Skill 44; with no key it says so")

    def test_a7_show_my_campaign_and_the_yes_command_work_from_the_installed_copy(self):
        self.assertEqual(0, self.install.returncode, self.install.stderr[-2000:])
        started = run([sys.executable, "-I", "-B", str(self.cli), "start", "--client-id", "client-a", "--location-id", "location-a",
                       "--location-name", "Example Company", "--offer", "Evening class", "--timezone", "America/New_York",
                       "--currency", "USD"], home=self.home, env_more=self.env, cwd=self.base)
        self.assertEqual(0, started.returncode, started.stderr[-2000:])
        self.assertIn("There is no board here. Say 'show my campaign' to see where things stand.", started.stdout,
                      "said once, the first time anything is asked here")
        run_id = re.search(r"Its name here is (\S+)\.", started.stdout).group(1)
        drive = run([sys.executable, "-I", "-B", str(self.cli), "say", "--client-id", "client-a", "--run-id", run_id, "let me drive"],
                    home=self.home, env_more=self.env, cwd=self.base)
        self.assertEqual(0, drive.returncode, drive.stderr[-2000:])
        self.assertIn("The app is not turned on for you yet. I can do it here.", drive.stdout)
        self.assertNotIn("There is no board here", drive.stdout, "the board sentence was already said once")
        shown = run([sys.executable, "-I", "-B", str(self.cli), "say", "--client-id", "client-a", "--run-id", run_id,
                     "show my campaign"], home=self.home, env_more=self.env, cwd=self.base)
        self.assertEqual(0, shown.returncode, shown.stderr[-2000:])
        self.assertIn("Evening class", shown.stdout)
        page = re.search(r"Page file: (.+)", shown.stdout).group(1).strip()
        self.assertTrue(Path(page).is_file(), shown.stdout[-800:])
        self.assertTrue(str(Path(page)).startswith(str(self.data)), "the page sits under the install's own data folder")
        self.assertNotIn("There is no board here", shown.stdout, "the board sentence is said once, not again")
        self.assertNotIn("The app is not turned on for you yet", shown.stdout)

        request = {"kind": "publish", "action": "page.publish", "object": {"kind": "page", "id": f"{run_id}:solo:A", "revision": 1},
                   "plan": "Publish the page for solo owners.", "audience": "Solo owners who clicked the ad", "amount": None,
                   "expires_at": "2030-01-01T00:00:00Z", "undo": "The page goes back to a draft."}
        asked = run([sys.executable, "-I", "-B", str(self.cli), "do", "--client-id", "client-a", "--run-id", run_id,
                     "--action", "approval.ask", "--inputs", json.dumps({"request": request})],
                    home=self.home, env_more=self.env, cwd=self.base)
        self.assertEqual(0, asked.returncode, asked.stderr[-2000:])
        line = [l for l in asked.stdout.splitlines() if " yes --approval-id " in l][0]
        approval_id = re.search(r"--approval-id (\S+)", line).group(1)
        fingerprint = re.search(r"--expect (\S+)", line).group(1)
        yes = [sys.executable, "-I", str(self.skill / "owner" / "cli.py"), "yes", "--approval-id", approval_id, "--expect", fingerprint]
        refused = run(yes, home=self.home, env_more=self.env, stdin="yes\n", cwd=self.base)
        self.assertEqual(4, refused.returncode, "a pipe is not the person's terminal")
        self.assertIn("separate Terminal", refused.stderr)
        code, output = _on_a_terminal(yes, self.home, self.env)
        self.assertEqual(0, code, output)
        self.assertIn("Approved " + approval_id, output)
        back = run([sys.executable, "-I", "-B", str(self.cli), "take-back", "--approval-id", approval_id],
                   home=self.home, env_more=self.env, cwd=self.base)
        self.assertEqual(0, back.returncode, back.stderr[-500:])
        self.assertIn("taken back", back.stdout.lower())


def _on_a_terminal(argv, home, env_more, answer=b"yes\n"):
    """Run a command with a pseudo-terminal as its input, the way the person's own Terminal window is."""
    master, slave = pty.openpty()
    env = child_env(home, env_more)
    proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env, close_fds=True,
                            start_new_session=True)
    os.close(slave)
    written, output, deadline = False, b"", time.time() + 60
    try:
        while time.time() < deadline:
            ready, _, _ = select.select([master], [], [], 0.2)
            if ready:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    chunk = b""
                if not chunk:
                    break
                output += chunk
                if not written and b"Type yes" in output:
                    os.write(master, answer)
                    written = True
            elif proc.poll() is not None:
                break
        code = proc.wait(timeout=30)
    finally:
        os.close(master)
    return code, output.decode("utf-8", "replace")


if __name__ == "__main__":
    unittest.main()
