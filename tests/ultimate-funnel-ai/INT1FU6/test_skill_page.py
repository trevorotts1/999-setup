"""INT1FU6: the skill page names both ways of working, and every line it gives is one the real files accept.

Nothing stands in for anything: each command on the page is run as written, from the real skill folder, with
its data folder and home in scratch. No credential, provider, browser or real home folder is touched.
"""
import json
import os
import pty
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[3] / ".claude" / "skills" / "ultimate-funnel-ai"
PAGE = (SKILL / "SKILL.md").read_text(encoding="utf-8")
README = (SKILL / "owner" / "README.md").read_text(encoding="utf-8")
CLI = "standalone/cli.py"
WORDS = {"start", "say", "do", "show", "yes"}


def section(title):
    """The text under one `## ` heading, up to the next."""
    return PAGE.split(f"\n## {title}\n", 1)[1].split("\n## ", 1)[0]


def page_lines():
    """Every `python3 standalone/cli.py ...` command in the page's code blocks, as a shell would split it."""
    found = {}
    for block in re.findall(r"```bash\n(.*?)```", PAGE, re.S):
        words = shlex.split(block.replace("\\\n", " "))
        starts = [i for i, word in enumerate(words) if word == "python3"]
        for begin, end in zip(starts, starts[1:] + [None]):
            if words[begin + 1] == CLI:
                found[words[begin + 2]] = words[begin + 1:end]
    return found


class SkillPage(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home, self.data = Path(scratch.name) / "home", Path(scratch.name) / "data"
        self.home.mkdir()
        self.data.mkdir()

    def run_line(self, argv, stdin=subprocess.DEVNULL, **settings):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "LANG": "C.UTF-8", "PYTHONIOENCODING": "utf-8",
               "UFA_OWNER_DATA_DIR": str(self.data), **settings}
        return subprocess.run([sys.executable, "-B", *argv], cwd=SKILL, env=env, stdin=stdin,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", timeout=120)

    def files(self):
        return sorted(str(path.relative_to(self.data)) for path in self.data.rglob("*"))

    def test_a1_the_page_has_both_ways_and_no_longer_says_paired_mode_only(self):
        self.assertNotIn("paired mode only", " ".join(PAGE.replace("*", "").split()).lower())
        paired, alone = section("Paired with OpenClaw"), section("By itself (no OpenClaw)")
        self.assertIn("remains the only writer", paired)
        self.assertIn("Nothing here switches to a local engine when the service is unreachable", " ".join(paired.split()))
        for name in ("standalone/GUIDE.md", CLI):
            self.assertIn(name, alone)
            self.assertTrue((SKILL / name).is_file(), name)
        self.assertIn("standalone/GUIDE.md", PAGE.split("---\n", 2)[1], "the description a model reads first names it too")

    def test_a2_each_mark_the_page_names_makes_every_line_step_aside_and_write_nothing(self):
        flat = " ".join(PAGE.split())
        self.assertIn("with an OpenClaw engine connected there is no local writer", flat)
        for said in ("`UFA_OWNER_MODE=paired`", "`UFA_PAIRED=1`", "`mode.json`", '`{"mode": "paired"}`'):
            self.assertIn(said, flat)
        marks = {"UFA_OWNER_MODE": {"UFA_OWNER_MODE": "paired"}, "UFA_PAIRED": {"UFA_PAIRED": "1"}, "mode.json": {}}
        for mark, settings in marks.items():
            if mark == "mode.json":
                (self.data / mark).write_text(json.dumps({"mode": "paired"}), encoding="utf-8")
            before = self.files()
            for word, argv in page_lines().items():
                with self.subTest(mark=mark, word=word):
                    done = self.run_line(argv, **settings)
                    self.assertEqual(3, done.returncode, done.stdout + done.stderr)
                    self.assertEqual(before, self.files())

    def test_a3_the_owner_readme_says_where_show_my_campaign_reads_now(self):
        self.assertNotIn("until F57", README)
        self.assertIn("store.sqlite3", README)
        self.assertIn(f"`{CLI} show`", README)
        lines = page_lines()
        self.assertEqual(0, self.run_line(lines["start"]).returncode)
        self.assertIn("store.sqlite3", self.files())
        self.assertNotIn("stored", self.files(), "nothing fills the two plain files the other show reads")
        self.assertIn("Offer: Evening class", self.run_line(lines["show"]).stdout)

    def test_a4_every_cli_word_on_the_page_is_one_the_real_cli_accepts(self):
        said = set(re.findall(r"cli\.py ([a-z][a-z-]*)", PAGE))
        self.assertLessEqual(WORDS, said)
        self.assertEqual(WORDS, set(page_lines()))
        for word in said:
            with self.subTest(word=word):
                self.assertEqual(0, self.run_line([CLI, word, "--help"]).returncode)
        self.assertEqual(2, self.run_line([CLI, "nonsense", "--help"]).returncode, "a word it does not know is an error")

    def test_a5_every_line_runs_as_written_from_start_to_the_persons_yes(self):
        lines = page_lines()
        for word in ("start", "say", "do", "show"):
            done = self.run_line(lines[word])
            self.assertEqual(0, done.returncode, f"{word}: {done.stdout}{done.stderr}")
            if word == "do":
                asked = re.search(r" yes --approval-id (\S+) --expect ([0-9a-f]{64})", done.stdout)
        self.assertIn(f"approval {asked[1]}", done.stdout, "show names the yes that is waiting")
        yes = [{"APPROVAL_ID": asked[1], "FINGERPRINT": asked[2]}.get(part, part) for part in lines["yes"]]
        self.assertIn(asked[1], yes)
        refused = self.run_line(yes)
        self.assertEqual(4, refused.returncode)
        self.assertIn("separate Terminal", refused.stderr)
        master, slave = pty.openpty()  # the person's own Terminal window
        try:
            os.write(master, b"yes\n")
            given = self.run_line(yes, stdin=slave)
        finally:
            os.close(slave)
            os.close(master)
        self.assertEqual(0, given.returncode, given.stderr)
        self.assertIn(f"Approved {asked[1]}", given.stdout)


if __name__ == "__main__":
    unittest.main()
