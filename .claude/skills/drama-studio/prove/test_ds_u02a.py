#!/usr/bin/env python3
"""U02a, rule R-POP-5: no client reads "Option 1", "Option 2" or "Option 3" in this skill.

    python3 -m pytest .claude/skills/drama-studio/prove/test_ds_u02a.py

Standard library only, so `python3 <this file>` runs it too. No network, no key, no home folder.

Client-facing here means: the whole text of every shipped file that is not Python (the skill
page, the plugin manifests), and every string a shipped Python file could print. Code comments,
docstrings, test files and the prove/ folder are not client-facing.
"""
import ast
import pathlib
import re
import shutil
import tempfile
import unittest

SKILL = pathlib.Path(__file__).resolve().parent.parent
# "Option 2", "option-2", "Option **2**", "Options 1 / 2 / 3", and the words split over two lines.
# File names such as option3_runner.py have no gap before the number, so they do not match.
WORDS = re.compile(r"\boptions?[\s*#-]+[123]\b", re.IGNORECASE)


def client_text(path):
    """(first line, text) for each piece of `path` a client could read."""
    source = path.read_text(encoding="utf-8")
    if path.suffix != ".py":
        return [(1, source)]
    nodes = list(ast.walk(ast.parse(source)))
    docstrings = {id(n.body[0].value) for n in nodes
                  if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                  and ast.get_docstring(n, clean=False) is not None}
    return [(n.lineno, n.value) for n in nodes
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


def scan(skill):
    """Every client-facing hit under `skill`, as "file:line: words"."""
    hits = []
    for path in sorted(p for p in skill.rglob("*") if p.is_file()):
        rel = path.relative_to(skill)
        if rel.parts[0] == "prove" or path.name.startswith("test_"):
            continue
        for first, text in client_text(path):
            for m in WORDS.finditer(text):
                hits.append("%s:%d: %s" % (rel.as_posix(), first + text.count("\n", 0, m.start()),
                                           " ".join(m.group().split())))
    return hits


class OptionWordingRetired(unittest.TestCase):
    def setUp(self):
        # a clean install: the skill freshly copied into an empty scratch folder
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.skill = pathlib.Path(scratch.name) / "drama-studio"
        shutil.copytree(SKILL, self.skill, ignore=shutil.ignore_patterns("__pycache__", ".*_cache", ".DS_Store"))

    def new_hits(self, rel, text):
        """The hits that appear when `text` is added to the end of `rel`; the file is put back."""
        path = self.skill / rel
        original = path.read_text(encoding="utf-8")
        before = scan(self.skill)
        path.write_text(original + text, encoding="utf-8")
        try:
            return [h for h in scan(self.skill) if h not in before]
        finally:
            path.write_text(original, encoding="utf-8")

    def test_no_client_facing_string_names_a_numbered_option(self):
        hits = scan(self.skill)
        self.assertEqual(hits, [], "a client can still read:\n  " + "\n  ".join(hits))

    def test_planted_wording_turns_the_scan_red(self):
        for rel, text in (
                ("SKILL.md", "\nOption 2 starts the order.\n"),
                ("SKILL.md", "\nThe **Option-3** run.\n"),
                ("SKILL.md", "\nPick Option\n1 to wait.\n"),
                (".claude-plugin/plugin.json", '\n"the Option 2 watcher"\n'),
                ("hooks/hooks.json", '\n"options 1 / 2 / 3"\n'),
                ("studio.py", '\nprint("Option 2 is on")\n'),
                ("studio.py", '\nprint(f"{1} Option 2")\n')):
            with self.subTest(file=rel, planted=text):
                self.assertEqual(len(self.new_hits(rel, text)), 1)

    def test_text_no_client_reads_is_left_alone(self):
        for rel, text in (
                ("studio.py", "\n# Option 2\n"),
                ("studio.py", '\ndef planted():\n    """Option 2"""\n'),
                ("prove/test_ds_u02a.py", '\nprint("Option 2")\n'),
                ("SKILL.md", "\n`option3_runner.py` has 10 options; option 10 is the last.\n")):
            with self.subTest(file=rel, planted=text):
                self.assertEqual(self.new_hits(rel, text), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
