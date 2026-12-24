"""INT1FU5-A6: the real walk on the installed copy, with no stand-in at the joins.

A scratch home with no OpenClaw folder, the real pack.py install, then the installed cli.py: start, say,
do campaign.start, show and a yes typed on a pseudo-terminal, against the real composed engine
(ufa.campaign.composition.Engine from the pack's engine copy) and its real store. No answer of a live
account is needed or played: every step of this walk is local.
"""
from __future__ import annotations

import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

import support as S


def run(argv, *, home, env_more=None, stdin=None, timeout=300, cwd=None):
    env = S.clean_env(home, env_more)
    return subprocess.run(argv, env=env, cwd=str(cwd or S.ROOT), input=stdin, capture_output=True, text=True, timeout=timeout)


def _on_a_terminal(argv, home, env_more, answer=b"yes\n"):
    """Run a command with a pseudo-terminal as its input, the way the person's own Terminal window is."""
    master, slave = pty.openpty()
    env = S.clean_env(home, env_more)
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


class RealWalk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = S.scratch("f57-walk-")
        cls.home, cls.root, cls.data = cls.base / "home", cls.base / "root", cls.base / "data"
        for folder in (cls.home, cls.root, cls.data):
            folder.mkdir()
        cls.install = run([sys.executable, "-I", "-B", str(S.STANDALONE / "pack.py"), "install",
                           "--home", str(cls.home), "--config-root", str(cls.root)],
                          home=cls.home, cwd=cls.base)
        cls.skill = cls.root / "skills" / "ultimate-funnel-ai"
        cls.cli = cls.skill / "standalone" / "cli.py"
        cls.env = {"UFA_OWNER_DATA_DIR": str(cls.data)}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, True)

    def cli_run(self, *args, stdin=None):
        return run([sys.executable, "-I", "-B", str(self.cli), *args], home=self.home, env_more=self.env,
                   stdin=stdin, cwd=self.base)

    def test_a6_the_real_walk_from_start_to_a_yes(self):
        self.assertEqual(0, self.install.returncode, self.install.stderr[-3000:])
        self.assertFalse((self.home / ".openclaw").exists())
        self.assertFalse((self.root / "openclaw").exists())
        engine = self.skill / "standalone" / "engine" / "86-ultimate-funnel-ai" / "ufa"
        self.assertTrue((engine / "campaign" / "composition" / "engine.py").is_file(), "the installed engine is the composition")
        self.assertFalse((engine / "adapters" / "access" / "host.py").exists())

        started = self.cli_run("start", "--client-id", "client-a", "--location-id", "location-a", "--location-name",
                               "Example Company", "--offer", "Evening class", "--timezone", "America/New_York",
                               "--currency", "USD", "--goal", "Registrations")
        self.assertEqual(0, started.returncode, started.stderr[-2000:])
        self.assertIn("There is no board here. Say 'show my campaign' to see where things stand.", started.stdout)
        run_id = re.search(r"Its name here is (\S+)\.", started.stdout).group(1)

        said = self.cli_run("say", "--client-id", "client-a", "--run-id", run_id, "do it for me")
        self.assertEqual(0, said.returncode, said.stderr[-2000:])
        self.assertIn("I will go on step by step until I need your yes.", said.stdout)

        began = self.cli_run("do", "--client-id", "client-a", "--run-id", run_id, "--action", "campaign.start",
                             "--inputs", json.dumps({"goal": "Registrations", "offer_name": "Evening class"}))
        self.assertEqual(0, began.returncode, began.stderr[-2000:])
        self.assertIn("Your campaign has started.", began.stdout)

        drive = self.cli_run("say", "--client-id", "client-a", "--run-id", run_id, "let me drive")
        self.assertEqual(0, drive.returncode, drive.stderr[-2000:])
        self.assertIn("You are driving now.", drive.stdout)
        self.assertIn("The app is not turned on for you yet. I can do it here.", drive.stdout)

        shown = self.cli_run("show", "--client-id", "client-a", "--run-id", run_id)
        self.assertEqual(0, shown.returncode, shown.stderr[-2000:])
        for text in ("Evening class", "Working mode: drive_it_myself", "Goal: Registrations", "plan: working",
                     "Campaign " + run_id):
            self.assertIn(text, shown.stdout)
        page = re.search(r"Page file: (.+)", shown.stdout).group(1).strip()
        self.assertTrue(Path(page).is_file(), shown.stdout[-800:])
        self.assertTrue(str(Path(page)).startswith(str(self.data)), "the page sits under the install's own data folder")
        self.assertTrue((self.data / "store.sqlite3").is_file(), "the real composed store holds the campaign")

        request = {"kind": "publish", "action": "page.publish", "object": {"kind": "page", "id": f"{run_id}:solo:A", "revision": 1},
                   "plan": "Publish the page for solo owners.", "audience": "Solo owners who clicked the ad", "amount": None,
                   "expires_at": "2030-01-01T00:00:00Z", "undo": "The page goes back to a draft."}
        asked = self.cli_run("do", "--client-id", "client-a", "--run-id", run_id, "--action", "approval.ask",
                             "--inputs", json.dumps({"request": request}))
        self.assertEqual(0, asked.returncode, asked.stderr[-2000:])
        line = [row for row in asked.stdout.splitlines() if " yes --approval-id " in row][0]
        approval_id = re.search(r"--approval-id (\S+)", line).group(1)
        fingerprint = re.search(r"--expect (\S+)", line).group(1)
        waiting = self.cli_run("show", "--client-id", "client-a", "--run-id", run_id)
        self.assertEqual(0, waiting.returncode, waiting.stderr[-2000:])
        self.assertIn("Your yes:", waiting.stdout)
        self.assertIn(approval_id, waiting.stdout)

        yes = [sys.executable, "-I", "-B", str(self.cli), "yes", "--approval-id", approval_id, "--expect", fingerprint]
        piped = run(yes, home=self.home, env_more=self.env, stdin="yes\n", cwd=self.base)
        self.assertEqual(4, piped.returncode, "a pipe is not the person's own terminal")
        self.assertIn("separate Terminal", piped.stderr)
        code, output = _on_a_terminal(yes, self.home, self.env)
        self.assertEqual(0, code, output)
        self.assertIn("Approved " + approval_id, output)


if __name__ == "__main__":
    unittest.main()
